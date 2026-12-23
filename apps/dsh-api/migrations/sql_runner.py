"""把包含函数体的 SQL 脚本安全拆分为单条语句。

psycopg3 不支持一次 execute 多语句，因此迁移需要逐条执行；
拆分时必须正确跳过单引号、行注释、块注释与 $$ 美元引用。
"""

from __future__ import annotations

import re

_DOLLAR_TAG = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$")


def split_statements(sql: str) -> list[str]:
    statements: list[str] = []
    buffer: list[str] = []
    i = 0
    length = len(sql)

    while i < length:
        ch = sql[i]
        two = sql[i : i + 2]

        if two == "--":
            end = sql.find("\n", i)
            end = length if end == -1 else end
            buffer.append(sql[i:end])
            i = end
            continue

        if two == "/*":
            end = sql.find("*/", i + 2)
            end = length if end == -1 else end + 2
            buffer.append(sql[i:end])
            i = end
            continue

        if ch == "'":
            j = i + 1
            while j < length:
                if sql[j] == "'" and sql[j - 1] != "\\":
                    if j + 1 < length and sql[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            buffer.append(sql[i : j + 1])
            i = j + 1
            continue

        if ch == "$":
            match = _DOLLAR_TAG.match(sql, i)
            if match:
                tag = match.group(0)
                end = sql.find(tag, match.end())
                end = length if end == -1 else end + len(tag)
                buffer.append(sql[i:end])
                i = end
                continue

        if ch == ";":
            statement = "".join(buffer).strip()
            if statement:
                statements.append(statement)
            buffer = []
            i += 1
            continue

        buffer.append(ch)
        i += 1

    tail = "".join(buffer).strip()
    if tail:
        statements.append(tail)
    return statements
