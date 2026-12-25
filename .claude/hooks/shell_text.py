"""Read a Bash or PowerShell command line the way the two guard hooks need it.

Text that a command only writes to a file, or passes as a commit or PR message, is not
a command, so it is removed before the rules run. Anything else, such as a heredoc fed
to bash or python, is kept and checked. Stdlib only.
"""

import re
import shlex

PUNCTUATION = ";&|()<>\n"

# A redirect target. "$VAR" is allowed, "$(...)" is not.
_TARGET = r"""(?:"(?:[^"$`]|\$(?!\())*"|'[^']*'|(?:[^\s|<>;&()`$"']|\$(?!\())+)"""
_REDIRECT = rf"(?:[ \t]*\d?>>?[ \t]*{_TARGET})"
_HEREDOC = r"""<<-?[ \t]*(?:'\w+'|"\w+"|\w+)"""
_HEREDOC_RE = re.compile(r"""(?<!<)<<(-?)[ \t]*(['"]?)(\w+)\2""")

# The whole line must be one of these for its heredoc body to count as plain text.
_FILE_SINK_RE = re.compile(
    r"(?:[^|<>`()]*(?:&&|;))?[ \t]*"
    rf"(?:cat|tee(?:[ \t]+-a)?[ \t]+{_TARGET}){_REDIRECT}*"
    rf"[ \t]*{_HEREDOC}{_REDIRECT}*[ \t]*"
)
_MESSAGE = r"\b(?:git[ \t]+commit|gh[ \t]+pr[ \t]+(?:create|edit))\b"
_MESSAGE_SINK_RE = re.compile(
    rf".*{_MESSAGE}[^|`]*[ \t](?:-m|--message|-b|--body)[ =]"
    rf"\"\$\(cat[ \t]+{_HEREDOC}[ \t]*"
)

_HERE_STRING_RE = re.compile(
    r"""@(?P<quote>['"])[ \t]*\r?\n(?P<body>.*?)\r?\n(?P=quote)@(?P<tail>[^\n]*)""",
    re.DOTALL,
)
_PS_WRITER_RE = re.compile(
    r"\s*\|\s*(?:Set-Content|Add-Content|Out-File)\b[^|;&()]*", re.IGNORECASE
)
_PS_MESSAGE_RE = re.compile(rf"{_MESSAGE}[^|;]*\s(?:-m|--message|-b|--body)\s*$")


def _expands(quoted: bool, body: str) -> bool:
    """An unquoted body can run commands of its own."""
    return not quoted and ("$(" in body or "`" in body)


def strip_heredocs(command: str) -> str:
    lines = command.split("\n")
    kept: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index].rstrip("\r")
        kept.append(line)
        index += 1
        openings = _HEREDOC_RE.findall(line)
        if len(openings) != 1:
            continue
        if not (_FILE_SINK_RE.fullmatch(line) or _MESSAGE_SINK_RE.fullmatch(line)):
            continue
        dash, quote, delimiter = openings[0]
        for end in range(index, len(lines)):
            candidate = lines[end].rstrip("\r")
            if (candidate.lstrip("\t") if dash else candidate) == delimiter:
                if not _expands(bool(quote), "\n".join(lines[index:end])):
                    index = end + 1
                break
    return "\n".join(kept)


def strip_here_strings(command: str) -> str:
    def replace(match: re.Match[str]) -> str:
        before = match.string[: match.start()].rsplit("\n", 1)[-1]
        tail = match["tail"]
        is_text = _PS_WRITER_RE.fullmatch(tail.rstrip()) or _PS_MESSAGE_RE.search(
            before
        )
        if not is_text or _expands(match["quote"] == "'", match["body"]):
            return match[0]
        return "TEXT" + tail

    return _HERE_STRING_RE.sub(replace, command)


def tokenize(command: str, powershell: bool) -> list[str]:
    """Words and punctuation. A newline is punctuation, as it ends a command."""
    if powershell:
        # A backslash is a path separator here, not an escape.
        command = strip_here_strings(command).replace("\\", "/")
    else:
        command = strip_heredocs(command).replace("\\\n", " ")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=PUNCTUATION)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return command.split()


def is_punctuation(token: str) -> bool:
    return bool(token) and set(token) <= set(PUNCTUATION)


def program_name(token: str) -> str:
    name = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name.removesuffix(".exe")
