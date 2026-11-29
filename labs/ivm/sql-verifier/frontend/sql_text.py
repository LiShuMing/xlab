"""Narrow lexical compatibility for external identifier quoting."""

import re


def normalize_sql(sql):
    result, index = [], 0
    while index < len(sql):
        if sql.startswith("--", index):
            end = sql.find("\n", index)
            end = len(sql) if end < 0 else end
        elif sql.startswith("/*", index):
            end, depth = index + 2, 1
            while end < len(sql) and depth:
                if sql.startswith("/*", end):
                    depth += 1
                    end += 2
                elif sql.startswith("*/", end):
                    depth -= 1
                    end += 2
                else:
                    end += 1
            if depth:
                raise ValueError("unterminated SQL comment")
        elif sql[index] in "'\"`":
            quote, end = sql[index], index + 1
            chars = []
            while end < len(sql):
                if sql[end] == quote:
                    if end + 1 < len(sql) and sql[end + 1] == quote:
                        chars.append(quote)
                        end += 2
                        continue
                    break
                if (
                    quote == "'"
                    and sql[end] == "\\"
                    and index > 0
                    and sql[index - 1] in "Ee"
                    and (index < 2 or not (sql[index - 2].isalnum() or sql[index - 2] == "_"))
                ):
                    if end + 1 >= len(sql):
                        raise ValueError("unterminated escaped SQL string")
                    chars.extend(sql[end : end + 2])
                    end += 2
                    continue
                chars.append(sql[end])
                end += 1
            if end == len(sql):
                raise ValueError("unterminated quoted SQL token")
            end += 1
            if quote == "`":
                result.append('"' + "".join(chars).replace('"', '""') + '"')
                index = end
                continue
        elif sql[index] == "$" and (
            match := re.match(r"\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$", sql[index:])
        ):
            delimiter = match.group()
            end = sql.find(delimiter, index + len(delimiter))
            if end < 0:
                raise ValueError("unterminated dollar-quoted SQL string")
            end += len(delimiter)
        elif sql[index].isalpha() or sql[index] == "_":
            end = index + 1
            while end < len(sql) and (sql[end].isalnum() or sql[end] in "_$"):
                end += 1
            # Legacy TPC templates use RETURNS as an unquoted column/alias.
            # DuckDB reserves it; quote the same identifier without changing data.
            if sql[index:end].lower() == "returns":
                result.append('"' + sql[index:end] + '"')
                index = end
                continue
        else:
            end = index + 1
        result.append(sql[index:end])
        index = end
    return "".join(result)
