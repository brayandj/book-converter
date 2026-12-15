import re

SQL_START = re.compile(r"^(select|insert|create|update|delete|drop|alter)\b", re.IGNORECASE)
PROPERTY_START = re.compile(r"^[\w.\-]+\s*=\s*\S")
CONSOLE_START = re.compile(
    r"^(Exception in thread|Caused by:|at \S+\(|\d{4}-\d{2}-\d{2}[ T]|[\w.]+(Exception|Error)\b|Process finished|Error:)"
)
SHELL_STARTS = ("mvn ", "$ ", "curl ", "java -jar", "git ")
JAVA_PUNCTUATION = set(";{}=@(")


def detect_language(lines):
    first = lines[0].strip()
    if first.lower().startswith(("<!doctype", "<html")):
        return "html"
    if first.startswith("<"):
        return "xml"
    if SQL_START.match(first):
        return "sql"
    if first.startswith(("http://", "https://")):
        return "text"
    if first.startswith("{") and '"' in first:
        return "json"
    if first.startswith(SHELL_STARTS):
        return "bash"
    if PROPERTY_START.match(first) and ";" not in first and "(" not in first:
        return "properties"
    if CONSOLE_START.match(first) or not _has_java_punctuation(lines):
        return "text"
    return "java"


def _has_java_punctuation(lines):
    return any(character in JAVA_PUNCTUATION for line in lines for character in line)
