from __future__ import annotations

# 正常 Stop 的屏幕词是「本轮结束」。顶栏的「已结束」只是这一类的计数。
ROW_LABEL = {
    "running": "进行中",
    "ended": "本轮结束",
    "failed": "失败",
    "cancelled": "已取消",
    "unknown": "状态未知",
    "idle": "空闲",
    "absent": "未接入",
}
ROW_TAG = {
    "running": "RUN",
    "ended": "END",
    "failed": "FAIL",
    "cancelled": "CANCEL",
    "unknown": "UNK",
    "idle": "IDLE",
    "absent": "N/A",
}


def _quota_text(row: dict) -> str:
    five = row.get("pct")
    week = row.get("w")
    if five is not None and week is not None:
        return " 5h {:3d}% W {:3d}%".format(five, week)
    if five is not None:
        return " {:3d}%".format(five)
    if week is not None:
        return " W {:3d}%".format(week)
    return ""


def format_snapshot(snapshot: dict) -> str:
    counts = snapshot["counts"]
    lines = [
        "进行中 {running}  需关注 {attention}  已结束 {ended}".format(**counts)
    ]
    if not snapshot["rows"]:
        lines.append("（无会话）")
    for row in snapshot["rows"]:
        lines.append(
            "{tag} {label} {agent} {state}{pct}".format(
                tag=ROW_TAG[row["state"]],
                label=row["label"],
                agent=row["agent"],
                state=ROW_LABEL[row["state"]],
                pct=_quota_text(row),
            )
        )
        if row.get("pct") is None and row.get("meter"):
            lines[-1] += " " + row["meter"]
        if row.get("n") is not None:
            lines[-1] += " {}个".format(row["n"])
        if row.get("done"):
            lines[-1] += " 完成:" + row["done"]
    lines.append("CODEX 未接入")
    return "\n".join(lines)
