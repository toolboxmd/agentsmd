"""PreToolUse shell parsing, Elon records and cross-project rules."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

from agentsmd_dispatch import shell_candidate, tool_strings
from agentsmd_direction import (
    cached_value, git_root, run_git, target_session, write_cached,
)

# Elon gate: every Issue and PR an agent creates through `gh` carries the Elon
# record. The check runs on PreToolUse for every harness and blocks with exit 2,
# which Claude Code, Codex, Grok and the OpenCode plugin all honour.
ELON_FIELDS = (
    "Requirements and who asked",
    "Deleted",
    "Bottleneck",
    "Checked myself",
)
PLACEHOLDER = re.compile(r"^<[^>]*>$")
HEADING = re.compile(r"^\s*#{1,6}\s")
SEPARATORS = ("&&", "||", "|&", ";", "|", "\n")
VALUE_FLAGS = ("-R", "--repo", "--hostname")
# Create flags may precede the verb. Share global flag-value knowledge while
# keeping API parsing independent of Issue/PR-specific options.
CREATE_VALUE_FLAGS = VALUE_FLAGS + (
    "-a", "--assignee", "--attach", "--blocked-by", "--blocking", "-B", "--base",
    "-b", "--body", "-F", "--body-file", "-H", "--head", "-l", "--label",
    "-m", "--milestone", "--parent", "-p", "--project", "--recover",
    "-r", "--reviewer", "-T", "--template", "-t", "--title", "--type",
)
# Tools whose `command` is patch data, and tools whose `command` a shell runs.
PATCH_TOOLS = ("apply_patch",)
SHELL_TOOLS = ("Bash", "bash", "shell", "local_shell", "exec_command", "run_terminal_command")
# `gh api` options that take a value, and those that send fields and imply POST.
API_FIELDS = (("--raw-field", "-f"), ("--field", "-F"), ("--input", ""))
API_VALUE_FLAGS = API_FIELDS + (("--method", "-X"), ("--header", "-H"), ("--jq", "-q"),
                                ("--template", "-t"), ("--cache", ""), ("--preview", "-p"),
                                ("--hostname", ""))
API_CREATE = re.compile(r"^(?:https?://[^/]+)?/?repos/[^/]+/[^/]+/(issues|pulls)/?(?:\?.*)?$")


def field_label(field: str) -> re.Pattern[str]:
    """Match a field line: `**F:** v`, `**F**: v` or `F: v`, optionally a list item."""
    name = re.escape(field)
    return re.compile(
        r"^\s*(?:[-*+]\s+)?(?:\*\*" + name + r":\*\*|\*\*" + name + r"\*\*:|" + name + r":)\s*(.*)$",
        re.IGNORECASE,
    )


def field_value(body: str, field: str) -> str:
    lines = body.splitlines()
    for index, line in enumerate(lines):
        match = field_label(field).match(line)
        if not match:
            continue
        rest = match.group(1).strip()
        if not rest:
            for following in lines[index + 1:]:
                if not following.strip():
                    continue
                if HEADING.match(following) or any(
                    field_label(other).match(following) for other in ELON_FIELDS
                ):
                    break
                rest = following.strip().lstrip("-* ").strip()
                break
        return "" if PLACEHOLDER.match(rest) else rest
    return ""


class ShellCommand:
    def __init__(self, text: str, *, children: list[list["ShellCommand"]]):
        self.text = text
        self.stdin: str | None = None
        self.stdin_visible: str | None = None
        self.heredoc_text: list[str] = []
        self.piped = False
        self.children = children
        self.literals: dict[str, str] = {}


SUBSTITUTION = "__agentsmd_unknown_substitution__"


def shell_segments(command: str) -> list[ShellCommand]:
    return shell_region(command, 0, None)[0]


def heredoc_word(command: str, start: int) -> tuple[str, bool, int] | None:
    """Read one shell delimiter word, then remove its quotes without expansion."""
    index = start
    while index < len(command) and command[index] in " \t":
        index += 1
    begin, quote, quoted = index, "", False
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'":
            quoted = True
            index += 2
            continue
        if quote:
            if char == quote:
                quote = ""
        elif char in "'\"":
            quote, quoted = char, True
        elif char.isspace() or char in ";&|<>()":
            break
        index += 1
    if quote or index == begin:
        return None
    try:
        import shlex
        words = shlex.split(command[begin:index], posix=True)
    except ValueError:
        return None
    return (words[0], quoted, index) if len(words) == 1 else None


def shell_region(command: str, start: int,
                 closing: str | None, *, data_quote: bool = False) -> tuple[list[ShellCommand], int]:
    """Split a shell command into simple commands, each with its heredoc text
    and whether a pipe feeds it from the previous one.

    Quotes, escapes, comments and heredocs are respected; `&&`, `||`, `;`, `|` and
    unquoted newlines end a segment. A heredoc belongs to the segment that
    declares it, even when later segments share its line. As in the shell, only
    the last heredoc on stdin reaches the command; `3<<EOF` feeds another fd.
    """
    segments: list[ShellCommand] = []
    children: list[list[ShellCommand]] = []
    literals: dict[str, str] = {}
    piped: set[int] = set()
    heredocs: dict[int, str] = {}
    dynamic_heredocs: set[int] = set()
    current: list[str] = []
    pending: list[tuple[str, bool, int, bool, bool]] = []
    quote = '"' if data_quote else ""
    index = start
    arithmetic_depth = 0
    length = len(command)

    def close() -> None:
        segment = ShellCommand("".join(current), children=children.copy())
        segment.literals = literals.copy()
        segments.append(segment)
        literals.clear()
        current.clear()
        children.clear()

    def finish(end: int) -> tuple[list[ShellCommand], int]:
        close()
        for i, segment in enumerate(segments):
            segment.stdin_visible = heredocs.get(i)
            segment.stdin = None if i in dynamic_heredocs else segment.stdin_visible
            segment.piped = i in piped
        return segments, end

    while index < length:
        char = command[index]
        if quote == "'":
            current.append(char)
            if char == quote:
                quote = ""
            index += 1
            continue
        if char == "\\" and index + 1 < length:
            if command[index + 1] != "\n":
                current.append(command[index:index + 2])
            index += 2
            continue
        if data_quote and closing == "))":
            if char == "(":
                arithmetic_depth += 1
            elif char == ")":
                if arithmetic_depth:
                    arithmetic_depth -= 1
                elif command.startswith("))", index):
                    return finish(index + 2)
        if closing and char == closing and not quote:
            return finish(index + 1)
        if command.startswith("$((", index):
            arithmetic, index = shell_region(command, index + 3, "))", data_quote=True)
            # Arithmetic text is data. Only its actual substitutions execute.
            children.extend(child for entry in arithmetic for child in entry.children)
            current.append(SUBSTITUTION)
            continue
        if command.startswith("$(", index) or char == "`":
            offset, end = (2, ")") if char == "$" else (1, "`")
            child, index = shell_region(command, index + offset, end)
            children.append(child)
            marker = SUBSTITUTION + str(index)
            literal = literal_cat(child) if offset == 2 and quote == '"' else None
            if literal is not None:
                literals[marker] = literal
            current.append(marker)
            continue
        if quote:
            current.append(char)
            if char == quote and not data_quote:
                quote = ""
            index += 1
            continue
        if char in "'\"":
            quote = char
            current.append(char)
            index += 1
            continue
        # Scan visible function bodies conservatively, just like subshells;
        # resolving calls and parameters remains outside this parser.
        if not "".join(current).strip():
            function = re.match(r"(?:function +)?[A-Za-z_][A-Za-z0-9_]* *\( *\) *\{", command[index:])
            if function:
                child, index = shell_region(command, index + function.end(), "}")
                children.append(child)
                current.append(SUBSTITUTION)
                continue
        if char == "(":
            child, index = shell_region(command, index + 1, ")")
            if re.search(r"(?:^|\s)[A-Za-z_][A-Za-z0-9_]*=$", "".join(current)):
                # Array entries are data, but substitutions in them execute.
                children.extend(grandchild for entry in child for grandchild in entry.children)
            else:
                children.append(child)
            current.append(SUBSTITUTION)
            continue
        if char == ")":
            # Outside a substitution/subshell this terminates a case pattern.
            current.append(" ")
            index += 1
            continue
        if char == "#" and (not current or current[-1].isspace()):
            # Only an unquoted word starting with # opens a shell comment.
            # Leave its newline for segment and pending-heredoc handling.
            newline = command.find("\n", index)
            index = length if newline < 0 else newline
            continue
        if command.startswith("<<<", index):
            # Consume the whole here-string operator, not a heredoc at its tail.
            current.append("<<<")
            index += 3
            continue
        if command.startswith("<<", index):
            strip_tabs = command.startswith("<<-", index)
            delimiter = heredoc_word(command, index + (3 if strip_tabs else 2))
            if delimiter:
                # Digits that start a word before `<<` name the fd it feeds.
                digits = 0
                while digits < len(current) and current[-1 - digits].isdigit():
                    digits += 1
                fd = "".join(current[len(current) - digits:])
                stdin = True
                if digits and (digits == len(current) or current[-1 - digits].isspace()):
                    stdin = fd == "0"
                    del current[len(current) - digits:]
                word, quoted, index = delimiter
                pending.append((word, strip_tabs, len(segments), stdin, quoted))
                continue
        if char == "\n" and pending:
            # Heredoc bodies start on the next line.
            close()
            index += 1
            for word, strip_tabs, owner, stdin, quoted in pending:
                body: list[str] = []
                while index < length:
                    newline = command.find("\n", index)
                    line = command[index:] if newline < 0 else command[index:newline]
                    index = length if newline < 0 else newline + 1
                    if (line.lstrip("\t") if strip_tabs else line) == word:
                        break
                    body.append(line.lstrip("\t") if strip_tabs else line)
                content = "".join(line + "\n" for line in body)
                dynamic = False
                visible = content
                if not quoted:
                    # Quotes in the body are literal. Only substitutions run,
                    # with the same backslash rules as double-quoted text.
                    data, _ = shell_region(content, 0, None, data_quote=True)
                    segments[owner].children.extend(child for entry in data for child in entry.children)
                    dynamic = any(entry.children for entry in data)
                    visible = "".join(entry.text for entry in data)
                segments[owner].heredoc_text.append(visible)
                if stdin:
                    heredocs[owner] = content
                    if dynamic:
                        dynamic_heredocs.add(owner)
                    else:
                        dynamic_heredocs.discard(owner)
            pending.clear()
            continue
        separator = next((s for s in SEPARATORS if command.startswith(s, index)), None)
        if separator is None and char == "&":
            # A lone `&` backgrounds a command; `>&`, `<&` and `&>` are redirections.
            before = command[index - 1] if index else ""
            after = command[index + 1] if index + 1 < length else ""
            if before not in "<>" and after != ">":
                separator = "&"
        if separator:
            close()
            if separator in ("|", "|&"):
                piped.add(len(segments))
            index += len(separator)
            continue
        current.append(char)
        index += 1
    return finish(index)


def literal_cat(segments: list[ShellCommand]) -> str | None:
    """Resolve only an exact cat + stdin heredoc substitution, never execute it."""
    commands = [segment for segment in segments if segment.text.strip()]
    if len(commands) != 1:
        return None
    command = commands[0]
    if command.children or command.stdin is None or command.piped:
        return None
    try:
        import shlex
        words = shlex.split(command.text)
    except ValueError:
        return None
    return command.stdin.rstrip("\n") if words == ["cat"] else None


OUTPUTS = (">>", ">|", ">&", ">")


def redirections(words: list[str]) -> tuple[list[str], list[tuple[str, str, str]]]:
    """Split a simple command's arguments into operands and (fd, operator, target)
    redirections."""
    operands: list[str] = []
    redirects: list[tuple[str, str, str]] = []
    index = 1
    while index < len(words):
        word = words[index]
        index += 1
        match = re.match(r"^(\d*|&)(>>|>\||>&|>|<<<|<>|<&|<)(.*)$", word)
        if not match:
            operands.append(word)
            continue
        target = match.group(3)
        if not target and index < len(words):
            target = words[index]
            index += 1
        redirects.append((match.group(1), match.group(2), target))
    return operands, redirects


def track_writes(words: list[str], stdin: str | None, directory: Path,
                 written: dict[str, str | None]) -> str | None:
    """Record what one simple command leaves in the files it redirects to, and
    return what it writes to its stdout.

    `cat` without operands and `tee` copy stdin, which the hook knows only from a
    heredoc or a piped `cat`. Every other command writes content the hook cannot
    see, so its targets become unknown (None). As in the shell, only the last
    stdout redirection receives output; earlier `>` targets are truncated.
    """
    operands, redirects = redirections(words)
    name = os.path.basename(words[0]) if words else ""
    copies = name == "tee" or (name == "cat" and not operands)
    content = stdin if copies else None
    if (name == "echo" and len(operands) == 1
            and not operands[0].startswith("-") and "\\" not in operands[0]):
        content = " ".join(operands) + "\n"
    elif name == "printf" and operands:
        if operands[0] in ("%s", "%s\\n"):
            content = ("\n" if operands[0].endswith("n") else "").join(operands[1:])
            if operands[0].endswith("n"):
                content += "\n"
    files = [(fd, op, target) for fd, op, target in redirects
             if op in OUTPUTS and not (op == ">&" and (target.isdigit() or target == "-"))]
    stdout_files = [target for fd, _, target in files if fd in ("", "1", "&")]
    if name == "tee":
        append = any(o in ("-a", "--append") for o in operands)
        for target in (o for o in operands if not o.startswith("-")):
            record(resolve(directory, target), content, append, written)
    for fd, op, target in files:
        effective = fd in ("", "1", "&") and target == stdout_files[-1]
        data = content if effective else ("" if copies and fd not in ("&",) else None)
        record(resolve(directory, target), data, op == ">>", written)
    return None if stdout_files else content


def record(path: str, data: str | None, append: bool, written: dict[str, str | None]) -> None:
    if data is not None and append:
        prior = written[path] if path in written else read_file(path)
        data = None if prior is None else prior + data
    written[path] = data


def read_file(path: str) -> str | None:
    if not Path(path).is_absolute():
        return None
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""
    except OSError:
        return None


def option_value(words: list[str], index: int, long: str, short: str) -> tuple[str | None, int]:
    word = words[index]
    if word == long or (short and word == short):
        return (words[index + 1] if index + 1 < len(words) else None), 2
    if word.startswith(long + "="):
        return word[len(long) + 1:], 1
    if short and word.startswith(short) and len(word) > len(short):
        return word[len(short):].removeprefix("="), 1
    return None, 0


def gh_create_help(words: list[str]) -> bool:
    """Match only bare create help, optionally with one owner/repo selector."""
    if (len(words) < 4 or os.path.basename(words[0]) != "gh"
            or words[1] not in ("issue", "pr") or words[2] not in ("create", "new")):
        return False
    return bare_help(words[3:])


def bare_help(args: list[str]) -> bool:
    """Only exempt standalone help, never a flag value such as --title --help."""
    repo = None
    if len(args) == 3 and args[0] in ("-R", "--repo"):
        repo, args = args[1], args[2:]
    elif len(args) == 3 and args[1] in ("-R", "--repo"):
        repo, args = args[2], args[:1]
    elif len(args) == 2 and args[0].startswith("--repo="):
        repo, args = args[0][len("--repo="):], args[1:]
    elif len(args) == 2 and args[1].startswith("--repo="):
        repo, args = args[1][len("--repo="):], args[:1]
    if repo is not None and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) is None:
        return False
    return len(args) == 1 and args[0] in (
        "--help", "-h", "--help=true", "--help=TRUE", "--help=True",
        "--help=1", "--help=t", "--help=T",
    )


def executable_index(words: list[str]) -> int | None:
    """Locate a literal executable after ordinary assignment/exec prefixes."""
    index = 0
    while index < len(words):
        word = words[index]
        if re.match(r"[A-Za-z_][A-Za-z0-9_]*=", word):
            index += 1
            continue
        name = os.path.basename(word)
        if name not in ("env", "command", "exec"):
            return index
        index += 1
        while index < len(words) and words[index].startswith("-"):
            flag = words[index]
            if (name == "command" and flag in ("-v", "-V")) or flag in ("-S", "--split-string"):
                return None
            index += 2 if flag in ("-u", "--unset", "-C", "--chdir", "-a") else 1
    return None


def gh_positionals(words: list[str]) -> list[str]:
    """Read gh positional words without mistaking option values for verbs."""
    rest: list[str] = []
    skip = False
    operands, _ = redirections(words)
    for word in operands:
        if skip:
            skip = False
        elif word == "--":
            break
        elif word in CREATE_VALUE_FLAGS:
            skip = True
        elif not word.startswith("-"):
            rest.append(word)
    return rest


def gh_create(words: list[str], *, allow_help: bool = False) -> str | None:
    """Return `issue` or `pr` when words run `gh issue|pr create|new`."""
    if allow_help and gh_create_help(words):
        return None
    index = executable_index(words)
    if index is not None and os.path.basename(words[index]) == "gh":
        rest = gh_positionals(words[index:])
        if len(rest) >= 2 and rest[0] in ("issue", "pr") and rest[1] in ("create", "new"):
            return rest[0]
    return None


def body_file(value: str, stdin: str | None, directory: Path,
              written: dict[str, str | None]) -> tuple[str | None, str]:
    """Return what a body file holds when `gh` runs, and a note when the hook
    cannot read it. `-` is stdin."""
    if value == "-":
        return stdin, ""
    path = resolve(directory, value)
    if path in written:
        if written[path] is None:
            return None, (
                f"The command writes body file {value} with output the hook "
                "cannot read; write it only from a heredoc. "
            )
        return written[path], ""
    if not Path(path).is_absolute():
        return None, "A relative body file needs a known command working directory. "
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace"), ""
    except OSError:
        return None, (
            f"Body file {value} does not exist before the command and is "
            "not written by it; create it first or pass the body with "
            "--body-file -. "
        )


def create_body(words: list[str], stdin: str | None, directory: Path,
                written: dict[str, str | None]) -> tuple[str | None, str]:
    """Return the body a `gh issue|pr create` call supplies, if the hook can see it,
    and a note when a `--body-file` cannot be read."""
    sources: list[tuple[bool, str | None]] = []
    index = 0
    while index < len(words):
        value, used = option_value(words, index, "--body-file", "-F")
        if used:
            sources.append((True, value))
        else:
            value, used = option_value(words, index, "--body", "-b")
            if used:
                sources.append((False, value))
        index += used or 1
    if len(sources) > 1:
        return None, "Repeated --body/--body-file options are not supported; pass one body source. "
    if not sources or sources[0][1] is None or SUBSTITUTION in sources[0][1]:
        return None, ""
    file, value = sources[0]
    return body_file(value, stdin, directory, written) if file else (value, "")


def gh_api_request(words: list[str]) -> tuple[str, str, list[tuple[str, str | None]]] | None:
    """Return the effective HTTP method, endpoint and fields for a gh api request."""
    index = executable_index(words)
    if index is not None and os.path.basename(words[index]) == "gh":
        rest = words[index + 1:]
        start = 0
        while start < len(rest) and rest[start].startswith("-"):
            start += 2 if rest[start] in VALUE_FLAGS else 1
        if rest[start:start + 1] != ["api"]:
            return None
        method, endpoint = None, None
        fields = []
        position = start + 1
        while position < len(rest):
            # -i (--include) can prefix a value flag, as in -iX PUT or -if key=value.
            rest[position] = re.sub(r"^-i+(?=[A-Za-z])", "-", rest[position])
            for long, short in API_VALUE_FLAGS:
                value, used = option_value(rest, position, long, short)
                if used:
                    break
            if used:
                if long == "--method":
                    method = (value or "").upper()
                elif (long, short) in API_FIELDS:
                    fields.append((long, value))
                position += used
                continue
            if endpoint is None and not rest[position].startswith("-"):
                endpoint = rest[position]
            position += 1
        if endpoint:
            return method or ("POST" if fields else "GET"), endpoint, fields
    return None


def gh_api_create(words: list[str]) -> str | None:
    request = gh_api_request(words)
    if request and request[0] == "POST":
        match = API_CREATE.match(request[1])
        if match:
            return "issue" if match.group(1) == "issues" else "pr"
    return None


def api_body(words: list[str], stdin: str | None, directory: Path,
             written: dict[str, str | None]) -> tuple[str | None, str]:
    """Return the `body` field a `gh api` call sends, if the hook can see it.

    With `--input`, gh sends that file as the request body and moves field
    flags to the query string, so only its JSON `body` counts."""
    request = gh_api_request(words)
    fields = request[2] if request else []
    inputs = [value for flag, value in fields if flag == "--input"]
    if inputs:
        if inputs[-1] is None:
            return None, ""
        text, note = body_file(inputs[-1], stdin, directory, written)
        try:
            data = json.loads(text or "")
        except json.JSONDecodeError:
            data = None
        field = data.get("body") if isinstance(data, dict) else None
        return (field if isinstance(field, str) else None), note
    body, note = None, ""
    for flag, value in fields:
        if value and value.startswith("body="):
            body = value[len("body="):]
            if flag == "--field" and body.startswith("@"):
                body, note = body_file(body[1:], stdin, directory, written)
    return body, note


def resolve(directory: Path, value: str) -> str:
    path = Path(value).expanduser()
    return os.path.normpath(path if path.is_absolute() else directory / path)


def patch_data(text: str) -> bool:
    lines = text.strip().splitlines()
    return bool(lines) and lines[0].strip() == "*** Begin Patch" and lines[-1].strip() == "*** End Patch"


def command_strings(event_input: dict[str, object]) -> list[str]:
    """Return only the shell commands a tool call runs, never its description,
    prompt or patch data."""
    tool_input = event_input.get("tool_input")
    tool = event_input.get("tool_name")
    if not isinstance(tool_input, dict) or tool in PATCH_TOOLS:
        return []
    # Claude, Codex, Grok and OpenCode all put the shell command in `command`.
    strings = tool_strings(tool_input.get("command"))
    if tool in SHELL_TOOLS:
        return strings
    # Codex also sends apply_patch, nested in functions.exec too, as `command`;
    # without a shell tool name, a whole patch envelope is file data.
    return [text for text in strings if not patch_data(text)]


SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}


def resolved_stdin(words: list[str], stdin: str | None) -> str | None:
    for fd, op, target in redirections(["__redirects__", *words])[1]:
        if fd in ("", "0") and op not in OUTPUTS:
            stdin = target + "\n" if op == "<<<" and SUBSTITUTION not in target else None
    return stdin


def command_positions(words: list[str]) -> list[tuple[int, list[str]]]:
    """One conservative word-position scan for commands and their producers.

    Whole quoted examples stay one word. Only known read-only consumers
    exempt their argument data; arbitrary prefixes never hide a command.
    """
    executable = executable_index(words)
    if executable is not None:
        name = os.path.basename(words[executable])
        args = gh_positionals(words[executable:]) if name == "gh" else []
        if name in ("rg", "grep") or (len(args) >= 2
                and args[0] in ("issue", "pr")
                and args[1] in ("list", "view", "search")):
            return []
    return [(index, words[index:]) for index in range(len(words))]


def shell_script(args: list[str], stdin: str | None) -> str | None:
    """Find a literal -c script or stdin after consuming shell option values."""
    index = 0
    use_stdin = False
    while index < len(args):
        arg = args[index]
        if arg in ("-o", "-O", "+o", "+O", "--init-file", "--rcfile"):
            index += 2
            continue
        if arg == "--":
            index += 1
            break
        if not arg.startswith(("-", "+")):
            break
        # Bundled short flags such as -euo still give -o a separate value.
        if not arg.startswith("--") and any(flag in arg[1:] for flag in "oO"):
            index += 1
        if arg.startswith("-") and not arg.startswith("--") and "c" in arg:
            index += 1
            if index < len(args) and args[index] == "--":
                index += 1
            return args[index] if index < len(args) else None
        if arg.startswith("-") and not arg.startswith("--") and "s" in arg:
            use_stdin = True
        index += 1
    if use_stdin or index >= len(args) or args[index] == "/dev/stdin":
        return stdin
    return None


def shell_words(text: str) -> list[str]:
    """Use one word splitter for commands and visible unknown script input."""
    import shlex
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return text.split()


def project_roots(project_id: str | None = None) -> list[Path]:
    """Resolve local Chromeria IDs without starting a server or creating a DB."""
    import sqlite3
    from contextlib import closing

    data = Path.home() / ".t3/userdata"
    for name in ("chromeria-v2.sqlite", "state.sqlite"):
        database = data / name
        if not database.is_file():
            continue
        try:
            with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
                rows = db.execute("SELECT workspace_root FROM projection_projects "
                                  "WHERE deleted_at IS NULL AND (? IS NULL OR project_id = ?)",
                                  (project_id, project_id))
                return [Path(path) for path, in rows if isinstance(path, str)]
        except sqlite3.Error:
            continue
    return []


def github_identity(value: str, *, remote: bool = False) -> tuple[str, str] | None:
    """Parse a GitHub slug, GH_REPO URL or origin into owner and repository."""
    host = r"(?:https?://|ssh://git@|git@)github\.com[/:]"
    prefix = host if remote else rf"(?:{host}|github\.com/)?"
    match = re.fullmatch(prefix + r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?", value, re.I)
    if not match or any(part in (".", "..") for part in match.groups()):
        return None
    return match[1], match[2]


def github_repo(directory: Path, slug: str) -> Path | None:
    identity = github_identity(slug)
    if not identity:
        return None
    owner, name = identity
    root = git_root(str(directory)) or directory
    candidates = [root, root / name, root.parent / name, root.parent / owner / name,
                  root.parent.parent / owner / name, Path.home() / "dev" / owner / name,
                  Path.home() / "dev" / name]
    candidates.extend(path for path in project_roots() if path.name.lower() == name.lower())
    for path in dict.fromkeys(candidates):
        if (path / ".git").exists():
            remote = run_git(path, "config", "--get", "remote.origin.url")
            if remote and github_identity(remote.stdout.strip().lower(), remote=True) == (owner.lower(), name.lower()):
                return path.resolve()
    return None


def gh_repo(prefix: list[str]) -> str | None:
    return next((arg.removeprefix("GH_REPO=") for arg in reversed(prefix)
                 if arg.startswith("GH_REPO=")), os.environ.get("GH_REPO"))


def api_target(directory: Path, endpoint: str, prefix: list[str]) -> Path | None:
    repo = re.match(r"^(?:https://api\.github\.com)?/?repos/([^/?#]+/[^/?#]+)(?:[/?#]|$)", endpoint)
    if not repo:
        return None
    slug = repo[1]
    if "{owner}" in slug or "{repo}" in slug:
        source = gh_repo(prefix)
        if not source:
            if slug == "{owner}/{repo}":
                return git_root(str(directory))
            remote = run_git(directory, "config", "--get", "remote.origin.url")
            identity = github_identity(remote.stdout.strip(), remote=True) if remote else None
        else:
            identity = github_identity(source)
        if not identity:
            return None
        slug = slug.replace("{owner}", identity[0]).replace("{repo}", identity[1])
    return github_repo(directory, slug)


GH_WRITES = {
    "pr": {"create", "new", "merge", "edit", "review", "close", "reopen", "ready", "comment"},
    "issue": {"create", "new", "edit", "close", "reopen", "comment", "delete", "transfer"},
    "release": {"create", "edit", "delete", "upload", "delete-asset"},
}


def action_root(words: list[str], directory: Path) -> Path | None:
    index = executable_index(words)
    if index is None:
        return None
    name = os.path.basename(words[index])
    args = words[index + 1:]
    if name == "git" and "--dry-run" in args:
        return None
    if name == "git":
        while args and args[0].startswith("-"):
            flag = args.pop(0)
            if flag == "-C" and args:
                directory = Path(resolve(directory, args.pop(0)))
            elif flag.startswith("-C"):
                directory = Path(resolve(directory, flag[2:]))
            elif flag in ("-c", "--git-dir", "--work-tree", "--namespace") and args:
                args.pop(0)
        if not args or args[0] not in ("commit", "push") or args[1:] in (["--help"], ["-h"]):
            return None
    elif name == "gh":
        if len(args) >= 3 and args[0] in GH_WRITES and args[1] in GH_WRITES[args[0]] and bare_help(args[2:]):
            return None
        request = gh_api_request(words)
        if request:
            method, endpoint, _ = request
            if method not in ("POST", "PUT", "PATCH", "DELETE"):
                return None
            return api_target(directory, endpoint, words[:index])
        operands = gh_positionals(words[index:])
        if len(operands) < 2 or operands[1] not in GH_WRITES.get(operands[0], ()):
            return None
        if len(operands) > 2:
            url = re.match(r"https://github\.com/([^/]+/[^/]+)/", operands[2])
            if url:
                return github_repo(directory, url[1])
        i = 0
        while i < len(args):
            slug, _ = option_value(args, i, "--repo", "-R")
            if slug:
                return github_repo(directory, slug)
            i += 2 if args[i] in CREATE_VALUE_FLAGS else 1
        if source := gh_repo(words[:index]):
            return github_repo(directory, source)
    else:
        return None
    return git_root(str(directory))


CLAUDE_BASH_LIMIT = 30_000  # Larger outputs are persisted with only a preview.


class TargetRules:
    """PreToolUse can observe a request for the entire file, not its result."""
    def __init__(self, harness: str, session: str, cwd: Path):
        self.claude_limit = harness == "claude"
        self.session = target_session(harness, session)
        self.cwd = cwd
        self.start_root = None

    def check(self, root: Path | None, *, read_tool: str | None = None) -> str | None:
        if root is None:
            return None
        if self.start_root is None:
            self.start_root = git_root(cached_value(self.session, "start") or str(self.cwd))
        if root == self.start_root:
            return None
        rules = root / "AGENTS.md"
        if not rules.is_file():
            return None
        key = self.session + ":" + str(root)
        try:
            content = rules.read_bytes()
            # Claude Code counts JavaScript string units. Bind the decision
            # to the same bytes as the digest, including for non-ASCII files.
            preview = self.claude_limit and len(
                content.decode("utf-8", errors="replace").encode("utf-16-le")
            ) > 2 * CLAUDE_BASH_LIMIT
            value = hashlib.sha256(content).hexdigest()
            if preview:
                value += ":unrestricted-read"
                if read_tool == "cat":
                    return None
            if read_tool:
                write_cached(key, "read", value)
                return None
            if cached_value(key, "read") == value:
                return None
        except OSError as error:
            return f"AgentsMD blocked: cannot verify {rules}: {error}"
        import shlex
        method = (
            "use the Read tool without offset, limit or range"
            if preview else
            f"use the Read/read_file tool without offset, limit or range, or run `cat {shlex.quote(str(rules))}` on its own"
        )
        return f"AgentsMD blocked: Read {rules} in full ({method}), then run the same call again."

    def tool(self, tool: str, args: dict, directory: Path) -> str | None:
        if tool.endswith("tool_call"):
            name, arguments = args.get("name"), args.get("arguments")
            if not isinstance(name, str) or not isinstance(arguments, dict):
                return None
            if not name.endswith(("delegate_task", "t3_thread_launch")):
                return None
            tool, args = name, arguments
        if tool.endswith(("delegate_task", "t3_thread_launch")):
            workspace = args.get("workspaceStrategy")
            path = workspace.get("worktreePath") if isinstance(workspace, dict) else None
            if isinstance(path, str) and path:
                return self.check(git_root(resolve(directory, path)))
            target = args.get("target")
            project = target.get("projectId") if isinstance(target, dict) else None
            project = project or args.get("projectId")
            if isinstance(project, str) and project:
                roots = project_roots(project)
                if roots:
                    return self.check(git_root(str(roots[0])))
                if project.startswith(("/", ".", "~")):
                    return self.check(git_root(resolve(directory, project)))
                return self.check(github_repo(directory, project))
        path = None
        read_tool = "Read"
        if tool.lower() in ("read", "read_file") and not any(
                args.get(k) is not None
                for k in ("offset", "limit", "range", "start_line", "end_line", "pages")):
            path = args.get("file_path") or args.get("filePath") or args.get("path")
        elif tool in (*SHELL_TOOLS, ""):
            command = args.get("command")
            if isinstance(command, str) and "AGENTS.md" in command:
                words = shell_words(command)
                if words[:1] == ["cat"] and words[1:2] == ["--"]:
                    words.pop(1)
                if len(words) == 2 and words[0] in ("cat", "/bin/cat"):
                    path = words[1]
                    read_tool = "cat"
        if isinstance(path, str) and Path(path).name == "AGENTS.md":
            parent = Path(resolve(directory, path)).parent.resolve()
            if git_root(str(parent)) == parent:
                return self.check(parent, read_tool=read_tool)
        return None


class ShellInspection:
    """Whole-command evidence left after checking each executable create."""
    def __init__(self, rules: TargetRules | None) -> None:
        self.rules = rules
        self.shell_input = False
        self.unchecked: list[str] = []


def visible_script_create(text: str) -> bool:
    """Classify visible gh words with the same option arities as bare creates."""
    text = text.replace("\\\n", "")
    # Unknown producers may turn an escape into a word boundary (zsh echo's
    # \n is a required case). Do not decode output; conservatively check both
    # the literal words and possible boundaries with the same gh classifier.
    quoted = text.translate(str.maketrans({"'": " ", '"': " "}))
    for visible in (text, quoted, re.sub(r"\\.", " ", quoted)):
        words = shell_words(visible)
        if any(os.path.basename(word) == "gh" and gh_create(words[index:]) is not None
               for index, word in enumerate(words)):
            return True
    return False


def check_shell_script(segments: list[ShellCommand], directory: Path,
                       written: dict[str, str | None], inspection: ShellInspection,
                       *, allow_help: bool = False) -> str | None:
    stdout: str | None = None
    for segment in segments:
        literal_data: list[tuple[int, int]] = []
        for child in segment.children:
            begin = len(inspection.unchecked)
            blocked = check_shell_script(child, directory, written, inspection)
            if blocked:
                return blocked
            if literal_cat(child) is not None:
                literal_data.append((begin, len(inspection.unchecked)))
        words = shell_words(segment.text)
        if not words:
            stdout = None
            continue
        words = [segment.literals.get(word, word) for word in words]
        words = ["--body=" + segment.literals[word[7:]]
                 if word.startswith("--body=") and word[7:] in segment.literals else word
                 for word in words]
        own_stdin = segment.stdin_visible is not None
        stdin = segment.stdin if own_stdin else (stdout if segment.piped else None)
        stdin = resolved_stdin(words, stdin)
        if words[0] == "cd" and len(words) >= 2:
            target = Path(words[2] if words[1] == "--" and len(words) > 2 else words[1]).expanduser()
            directory = target if target.is_absolute() else directory / target
            stdout = None
            inspection.unchecked.extend([" ".join(words), *segment.heredoc_text])
            continue
        if inspection.rules:
            blocked = inspection.rules.check(action_root(words, directory))
            if blocked:
                return blocked
        positions = command_positions(words)
        executable = executable_index(words)
        # Unclassified wrappers still make redirected file contents unknown.
        producer = words[executable:] if executable is not None else words
        stdout = track_writes(producer, stdin, directory, written)
        residual = words.copy()
        data = segment.heredoc_text.copy()
        found = []
        for index, candidate in positions:
            name = os.path.basename(candidate[0])
            if name in SHELLS:
                args = redirections(candidate)[0]
                literal = shell_script(args, None)
                literal_c = literal is not None and SUBSTITUTION not in literal
                if not literal_c:
                    inspection.shell_input = True
                # Script pipes and compound stdin are deliberately unmodeled.
                # Only the actual executable may consume known direct input.
                direct = resolved_stdin(words, segment.stdin if own_stdin else None)
                script = literal if literal_c else (shell_script(args, direct)
                                                    if index == executable else None)
                if script is not None and SUBSTITUTION not in script:
                    blocked = check_shell_script(shell_segments(script), directory, written, inspection)
                    if blocked:
                        return blocked
                    # The parsed script contributes its own unchecked words;
                    # do not count the original quoted copy a second time.
                    target = script if literal_c else script.removesuffix("\n")
                    for position, word in enumerate(residual):
                        prefix = word[:-len(target)] if target and word.endswith(target) else ""
                        if word == target or (not literal_c and re.fullmatch(r"\d*<<<", prefix)):
                            residual[position] = ""
                            break
                    if not literal_c:
                        for position, content in enumerate(data):
                            if content.replace("\\\n", "") == script.replace("\\\n", ""):
                                del data[position]
                                break
            if name != "gh":
                continue
            kind = gh_create(candidate, allow_help=allow_help and index == 0)
            api = kind is None
            if api:
                kind = gh_api_create(candidate)
            if kind is not None:
                found.append((index, candidate, kind, api))
        if not found:
            inspection.unchecked.extend([" ".join(residual), *data])
            continue
        # Every found suffix below is checked independently. Preserve prefix
        # data (e.g. awk's program) instead of authorizing an entire segment.
        for begin, end in reversed(literal_data):
            del inspection.unchecked[begin:end]
        first_create = min(entry[0] for entry in found)
        inspection.unchecked.append(" ".join(residual[:first_create]))
        for _, words, kind, api in found:
            read = api_body if api else create_body
            body, note = read(words, stdin, directory, written)
            missing = [f for f in ELON_FIELDS if not field_value(body or "", f)]
            if missing:
                noun = "Issue" if kind == "issue" else "PR"
                command = "gh api" if api else f"gh {kind} create"
                return (
                    f"AgentsMD blocked `{command}`: every {noun} needs an "
                    "Elon record in its body, one line per field: "
                    + ", ".join(ELON_FIELDS)
                    + ". Label each field as `**Deleted:** value`, "
                    "`**Deleted**: value` or `Deleted: value`, optionally as a "
                    "list item, with the value on the same or the next line. "
                    "Missing or empty: " + ", ".join(missing) + ". " + note
                    + "Apply the Elon method, then pass the body inline with "
                    "--body, as a heredoc with --body-file -, or with --body-file "
                    "naming a file that exists or that the same command writes "
                    "first with `cat > FILE <<'EOF'` or `tee FILE <<'EOF'`; the "
                    "hook cannot read piped variables. With `gh api`, send it "
                    "as `-f body=...`, `-F body=@FILE` or a JSON `--input` FILE. "
                    "Do not create it another way."
                )
    return None


def inspect_tool(event_input: dict[str, object], cwd: str, harness: str) -> str | None:
    """Check target rules and Elon records while keeping heredoc bodies as data."""
    directory = Path(cwd).absolute()
    session = event_input.get("session_id")
    args = event_input.get("tool_input")
    rules = None
    if isinstance(session, str) and session and isinstance(args, dict) and cwd:
        rules = TargetRules(harness, session, directory)
        workdir = args.get("workdir") or args.get("cwd")
        if isinstance(workdir, str):
            directory = Path(resolve(directory, workdir))
        blocked = rules.tool(str(event_input.get("tool_name", "")), args, directory)
        if blocked:
            return blocked
    commands = command_strings(event_input)
    for text in commands:
        if not shell_candidate(text):
            continue
        segments = shell_segments(text)
        allow_help = (len(commands) == 1 and len(segments) == 1
                      and not segments[0].children
                      and re.fullmatch(r"[-A-Za-z0-9 _./=:,@+]+", text) is not None)
        inspection = ShellInspection(rules)
        blocked = check_shell_script(segments, directory, {}, inspection, allow_help=allow_help)
        if blocked:
            return blocked
        if inspection.shell_input and visible_script_create("\n".join(inspection.unchecked)):
            return ("AgentsMD blocked shell-fed gh create: a shell executes input "
                    "outside a fully parsed literal -c script, and the whole command "
                    "contains a visible gh issue|pr create|new that has not received "
                    "its own record check. Use a literal -c script or direct literal "
                    "heredoc/here-string with a verifiable record.")
    return None
