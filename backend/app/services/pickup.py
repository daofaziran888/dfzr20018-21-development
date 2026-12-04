"""可提库存筛选与预核回执领域服务。

采购员在仓储管理中按"覆盖实物的样本"筛选可提批次：

- 每次筛选生成一份结果快照（结果依据），候选提货凭据分页读取同一快照，
  跨页共用同一次结果；之后补齐数据的批次只出现在新的筛选里。
- 覆盖判断按实物样本：同品种、同标准但样本不同的检测报告不能借给他批。
- 提交所选实物后签发预核回执，回执仅绑定同一采购单与所选实际数量，
  重复采购确认返回原回执，不增加第二份提货量。
- 采购订单下达时消费候选提货凭据，并把回执证据写入订单。
- 质检更正样本后生成"解除回执"通知，先在途，送达采购工作台后订单留待
  重新核验；重新打开旧候选保留原选并说明失效项目，不会悄悄指向下一批。
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from typing import Any

from app.store import store

SNAPSHOT = "snapshot"
VOUCHER = "voucher"
RECEIPT = "receipt"
MESSAGE = "message"
CORRECTION = "correction"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _num(value: Any) -> float:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return 0.0


def _fmt_qty(value: float) -> int | float:
    return int(value) if float(value).is_integer() else round(value, 3)


class PickupDocStore:
    """提货域文档存储：与业务模块同一个 SQLite 文件，独立表互不影响。"""

    def __init__(self, path: Path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS pickup_docs ("
                "kind TEXT NOT NULL, doc_id TEXT NOT NULL, doc TEXT NOT NULL, "
                "PRIMARY KEY (kind, doc_id))"
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def all(self, kind: str) -> list[dict[str, Any]]:
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT doc FROM pickup_docs WHERE kind=? ORDER BY rowid", (kind,)
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def get(self, kind: str, doc_id: str) -> dict[str, Any] | None:
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT doc FROM pickup_docs WHERE kind=? AND doc_id=?",
                (kind, doc_id),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def put_many(self, docs: list[tuple[str, str, dict[str, Any]]]) -> None:
        with closing(self.connect()) as db, db:
            db.executemany(
                "INSERT OR REPLACE INTO pickup_docs VALUES (?,?,?)",
                [
                    (kind, doc_id, json.dumps(doc, ensure_ascii=False))
                    for kind, doc_id, doc in docs
                ],
            )


class PickupService:
    def __init__(self, docs: PickupDocStore):
        self.docs = docs

    # ---------- 编号 ----------
    def _next_id(self, kind: str, prefix: str, offset: int = 1) -> str:
        seq = len(self.docs.all(kind)) + offset
        return f"{prefix}-{datetime.now():%Y%m%d}-{seq:04d}"

    # ---------- 样本与覆盖 ----------
    def corrected_samples(self) -> set[str]:
        return {doc["样本编号"] for doc in self.docs.all(CORRECTION)}

    def _variety_of(self, report: dict[str, Any]) -> str:
        proc_no = report.get("关联加工批次")
        if proc_no:
            proc = store.find_by_field("processing", "登记编号", proc_no)
            if proc and proc.get("成品名称"):
                return str(proc["成品名称"])
        harvest_no = report.get("关联采收批次")
        if harvest_no:
            harvest = store.find_by_field("harvest", "登记编号", harvest_no)
            if harvest:
                seed = store.find_by_field(
                    "seed_source", "登记编号", harvest.get("种源编号", ""))
                if seed:
                    return str(seed.get("品种名称", ""))
        return ""

    def available_qty(self, batch_no: str, wh: dict[str, Any] | None = None) -> float:
        """可提数量 = 入库数量 - 有效回执锁定 - 已消费提货量。"""
        if wh is None:
            wh = store.find_by_field("warehouse", "登记编号", batch_no)
        if wh is None:
            return 0.0
        locked = sum(
            _num(doc.get("锁定数量"))
            for doc in self.docs.all(RECEIPT)
            if doc.get("批次编号") == batch_no and doc.get("状态") in ("有效", "已消费")
        )
        return _num(wh.get("入库数量")) - locked

    def coverage(self, batch_no: str) -> dict[str, Any]:
        """按实际覆盖判断批次是否可提，返回覆盖明细与失效原因。

        报告样本必须属于本批覆盖样本：同品种、同标准而样本不同的报告
        不能借给别批使用。
        """
        info: dict[str, Any] = {
            "批次编号": batch_no,
            "仓储状态": "",
            "报告编号": "",
            "报告样本": "",
            "覆盖样本": [],
            "检测标准": "",
            "药材品种": "",
            "可提数量": 0,
            "失效原因": [],
            "可提": False,
        }
        reasons: list[str] = info["失效原因"]
        wh = store.find_by_field("warehouse", "登记编号", batch_no)
        if wh is None:
            reasons.append(f"仓储批次 {batch_no} 不存在")
            return info
        info["仓储状态"] = str(wh.get("status", ""))
        if wh.get("status") != "已确认":
            reasons.append(f"仓储批次状态为{wh.get('status')}，未完成入库确认")
        samples = [
            item.strip()
            for item in str(wh.get("覆盖样本", "")).replace("，", ",").split(",")
            if item.strip()
        ]
        info["覆盖样本"] = samples
        report_no = str(wh.get("关联检测报告", "")).strip()
        info["报告编号"] = report_no
        report = (
            store.find_by_field("quality_test", "登记编号", report_no)
            if report_no else None
        )
        if report is None:
            reasons.append(f"关联检测报告 {report_no or '未登记'} 不存在")
        else:
            if report.get("status") != "已确认":
                reasons.append(f"检测报告 {report_no} 状态为{report.get('status')}，未确认")
            info["检测标准"] = str(report.get("检测标准", ""))
            info["药材品种"] = self._variety_of(report)
            sample = str(report.get("样本编号", "")).strip()
            info["报告样本"] = sample
            if not sample:
                reasons.append(f"检测报告 {report_no} 未登记样本编号，无法判断实际覆盖")
            elif sample not in samples:
                reasons.append(
                    f"报告 {report_no} 的样本 {sample} 未覆盖本批实物"
                    f"（本批覆盖样本：{'、'.join(samples) or '无'}），"
                    "同品种同标准的他批报告不能借用"
                )
            elif sample in self.corrected_samples():
                reasons.append(f"样本 {sample} 已被质检更正，覆盖失效")
        info["可提数量"] = _fmt_qty(self.available_qty(batch_no, wh))
        if _num(info["可提数量"]) <= 0:
            reasons.append("可提数量不足")
        info["可提"] = not reasons
        return info

    # ---------- 筛选：结果快照（结果依据） ----------
    def create_search(self, filters: dict[str, str], size: int = 20) -> dict[str, Any]:
        sample_q = (filters.get("样本编号") or "").strip()
        variety_q = (filters.get("药材品种") or "").strip().casefold()
        standard_q = (filters.get("检测标准") or "").strip().casefold()
        matched: list[dict[str, Any]] = []
        for wh in store.rows("warehouse"):
            batch_no = str(wh.get("登记编号", "")).strip()
            if not batch_no:
                continue
            cov = self.coverage(batch_no)
            if not cov["可提"]:
                continue
            if sample_q and cov["报告样本"] != sample_q:
                continue
            if variety_q and variety_q not in cov["药材品种"].casefold():
                continue
            if standard_q and standard_q not in cov["检测标准"].casefold():
                continue
            matched.append(cov)
        snap_id = self._next_id(SNAPSHOT, "SNP")
        base = len(self.docs.all(VOUCHER))
        docs: list[tuple[str, str, dict[str, Any]]] = []
        voucher_ids: list[str] = []
        for index, cov in enumerate(matched, start=1):
            vid = f"PKV-{datetime.now():%Y%m%d}-{base + index:04d}"
            voucher = {
                "凭据编号": vid,
                "快照编号": snap_id,
                "批次编号": cov["批次编号"],
                "药材品种": cov["药材品种"],
                "检测标准": cov["检测标准"],
                "报告编号": cov["报告编号"],
                "报告样本": cov["报告样本"],
                "覆盖样本": cov["覆盖样本"],
                "可提数量": cov["可提数量"],
                "状态": "候选",
                "采购单号": "",
                "失效原因": "",
                "创建时间": _now(),
            }
            docs.append((VOUCHER, vid, voucher))
            voucher_ids.append(vid)
        snapshot = {
            "快照编号": snap_id,
            "创建时间": _now(),
            "筛选条件": {key: value for key, value in filters.items() if value},
            "凭据列表": voucher_ids,
            "选定凭据": "",
            "总数": len(voucher_ids),
        }
        docs.append((SNAPSHOT, snap_id, snapshot))
        self.docs.put_many(docs)
        return {"快照编号": snap_id, "总数": len(voucher_ids), "size": size}

    def get_snapshot(self, snap_id: str) -> dict[str, Any] | None:
        return self.docs.get(SNAPSHOT, snap_id)

    def get_voucher(self, voucher_id: str) -> dict[str, Any] | None:
        return self.docs.get(VOUCHER, voucher_id)

    def list_candidates(self, snap_id: str, page: int, size: int) -> dict[str, Any] | None:
        """分页读取候选凭据：始终取自同一份结果快照，跨页共用同一次结果依据。"""
        snap = self.docs.get(SNAPSHOT, snap_id)
        if snap is None:
            return None
        ids = snap["凭据列表"]
        start = (page - 1) * size
        items = [self.docs.get(VOUCHER, vid) for vid in ids[start:start + size]]
        return {
            "快照编号": snap_id,
            "总数": len(ids),
            "page": page,
            "size": size,
            "items": items,
            "结果依据": f"快照 {snap_id}（{snap['创建时间']} 生成，跨页共用同一次筛选结果）",
        }

    def reopen_search(self, snap_id: str) -> dict[str, Any] | None:
        """重新打开旧候选：保留原选凭据，逐项说明失效原因，不悄悄改选下一批。"""
        snap = self.docs.get(SNAPSHOT, snap_id)
        if snap is None:
            return None
        items = []
        for vid in snap["凭据列表"]:
            voucher = self.docs.get(VOUCHER, vid)
            if voucher is None:
                continue
            cov = self.coverage(voucher["批次编号"])
            reason = voucher.get("失效原因") or ""
            if not reason and cov["失效原因"]:
                reason = "；".join(cov["失效原因"])
            if voucher.get("状态") == "已消费" and not reason:
                reason = "凭据已随订单下达消费"
            current_valid = voucher.get("状态") in ("候选", "已选定") and cov["可提"]
            items.append({
                **voucher,
                "当前有效": current_valid,
                "失效说明": reason,
                "当前可提数量": cov["可提数量"],
            })
        return {
            "快照编号": snap_id,
            "创建时间": snap["创建时间"],
            "筛选条件": snap["筛选条件"],
            "原选凭据": snap.get("选定凭据") or "",
            "候选": items,
            "说明": "重新打开旧候选：原选凭据保留并标注失效项目，不会悄悄指向下一批；"
                    "未另选前订单仍绑定原凭据，新补齐数据的批次需重新筛选才会出现",
        }

    # ---------- 提交所选实物 → 预核回执 ----------
    def find_receipt(self, voucher_id: str, order_no: str) -> dict[str, Any] | None:
        found = None
        for doc in self.docs.all(RECEIPT):
            if doc.get("凭据编号") == voucher_id and doc.get("采购单号") == order_no:
                found = doc
        return found

    def active_receipt_for_order(self, order_no: str) -> dict[str, Any] | None:
        for doc in self.docs.all(RECEIPT):
            if doc.get("采购单号") == order_no and doc.get("状态") in ("有效", "已消费"):
                return doc
        return None

    def _issue_receipt(
        self,
        voucher: dict[str, Any],
        order_no: str,
        quantity: int | float,
        cov: dict[str, Any],
    ) -> dict[str, Any]:
        receipt_id = self._next_id(RECEIPT, "RCV")
        return {
            "回执编号": receipt_id,
            "凭据编号": voucher["凭据编号"],
            "快照编号": voucher["快照编号"],
            "采购单号": order_no,
            "批次编号": voucher["批次编号"],
            "锁定数量": quantity,
            "状态": "有效",
            "签发时间": _now(),
            "解除原因": "",
            "证据": {
                "批次编号": voucher["批次编号"],
                "报告编号": cov["报告编号"],
                "报告样本": cov["报告样本"],
                "检测标准": cov["检测标准"],
                "药材品种": cov["药材品种"],
                "签发时可提数量": cov["可提数量"],
            },
        }

    def _bind_order(
        self, order_no: str, voucher: dict[str, Any], quantity: int | float
    ) -> None:
        with store.edit("purchase"):
            order = store.find_by_field("purchase", "登记编号", order_no)
            if order is None:
                return
            order["关联提货凭据"] = voucher["凭据编号"]
            order["关联仓储批次"] = voucher["批次编号"]
            order["订购数量"] = quantity
            order["核验状态"] = "预核通过"
            order.pop("回执证据", None)

    def submit_selection(
        self, snap_id: str, voucher_id: str, order_no: str, quantity: Any
    ) -> tuple[dict[str, Any] | None, str]:
        """采购员提交所选实物：签发足量预核回执；同一采购单重复确认幂等。"""
        snap = self.docs.get(SNAPSHOT, snap_id)
        if snap is None:
            return None, f"结果快照 {snap_id} 不存在"
        voucher = self.docs.get(VOUCHER, voucher_id)
        if voucher is None or voucher.get("快照编号") != snap_id:
            return None, f"凭据 {voucher_id} 不属于快照 {snap_id}，请按同一次结果依据选择"
        order_no = order_no.strip()
        order = store.find_by_field("purchase", "登记编号", order_no)
        if order is None:
            return None, f"采购单 {order_no} 不存在，请先登记采购订单"
        if order.get("status") not in ("草稿", "待确认"):
            return None, f"采购单 {order_no} 状态为{order.get('status')}，不能绑定回执"
        qty = _num(quantity)
        if qty <= 0:
            return None, "申请数量必须大于 0"
        qty = _fmt_qty(qty)
        # 幂等：同一采购单 + 同一凭据 + 同一数量 → 返回原回执，不增加第二份提货量
        existing = self.find_receipt(voucher_id, order_no)
        if existing and existing.get("状态") in ("有效", "已消费"):
            if _num(existing.get("锁定数量")) == _num(qty):
                return existing, (
                    f"重复采购确认：回执 {existing['回执编号']} 已存在，"
                    "提货量未重复增加"
                )
            return None, (
                f"回执仅针对同一采购单和所选实际数量：回执 {existing['回执编号']} "
                f"已锁定 {existing['锁定数量']}，不能改为 {qty}"
            )
        if existing and existing.get("状态") == "已解除":
            return None, (
                f"原回执 {existing['回执编号']} 已解除"
                f"（{existing.get('解除原因')}），如需重提请使用另选"
            )
        other = self.active_receipt_for_order(order_no)
        if other and other.get("凭据编号") != voucher_id:
            return None, (
                f"采购单 {order_no} 已绑定回执 {other['回执编号']}"
                f"（批次 {other['批次编号']}），如需更换批次请使用另选"
            )
        if voucher.get("状态") == "已失效":
            return None, f"凭据 {voucher_id} 已失效：{voucher.get('失效原因')}"
        if voucher.get("状态") == "已消费":
            return None, f"凭据 {voucher_id} 已随订单下达消费"
        if voucher.get("状态") == "已选定" and voucher.get("采购单号") != order_no:
            return None, f"凭据 {voucher_id} 已被采购单 {voucher.get('采购单号')} 选定"
        cov = self.coverage(voucher["批次编号"])
        if not cov["可提"]:
            return None, (
                f"批次 {voucher['批次编号']} 当前不可提：{'；'.join(cov['失效原因'])}"
            )
        if _num(cov["可提数量"]) < _num(qty):
            return None, (
                f"库存不足：批次 {voucher['批次编号']} 可提 {cov['可提数量']}，"
                f"申请 {qty}，无法签发足量回执"
            )
        receipt = self._issue_receipt(voucher, order_no, qty, cov)
        voucher["状态"] = "已选定"
        voucher["采购单号"] = order_no
        snap["选定凭据"] = voucher_id
        self.docs.put_many([
            (RECEIPT, receipt["回执编号"], receipt),
            (VOUCHER, voucher_id, voucher),
            (SNAPSHOT, snap_id, snap),
        ])
        self._bind_order(order_no, voucher, qty)
        return receipt, (
            f"已签发预核回执 {receipt['回执编号']}："
            f"批次 {voucher['批次编号']} 锁定 {qty}，可用于申请下达"
        )

    # ---------- 下达：校验 + 消费 ----------
    def validate_placement(
        self, voucher_id: str, order_no: str, entry: dict[str, Any]
    ) -> str | None:
        voucher = self.docs.get(VOUCHER, voucher_id)
        if voucher is None:
            return f"提货凭据 {voucher_id} 不存在"
        if voucher.get("采购单号") and voucher["采购单号"] != order_no:
            return f"提货凭据 {voucher_id} 属于采购单 {voucher['采购单号']}，不能用于 {order_no}"
        receipt = self.find_receipt(voucher_id, order_no)
        if receipt is None:
            return (
                f"凭据 {voucher_id} 缺少预核回执，"
                "请先在仓储管理按样本筛选可提库存并提交所选实物"
            )
        if receipt.get("状态") == "已解除":
            return (
                f"预核回执 {receipt['回执编号']} 已解除"
                f"（{receipt.get('解除原因')}），该笔留待重新核验"
            )
        if voucher.get("批次编号") != str(entry.get("关联仓储批次", "")):
            return f"订单关联仓储批次与凭据批次 {voucher.get('批次编号')} 不一致"
        if receipt.get("状态") == "有效" and voucher.get("状态") == "已选定":
            return None
        if receipt.get("状态") == "已消费" and voucher.get("状态") == "已消费":
            return None  # 重复下达：幂等放行，消费环节不会重复扣减
        return f"凭据状态 {voucher.get('状态')} 与回执状态 {receipt.get('状态')} 不允许下达"

    def build_placement_evidence(
        self, voucher_id: str, order_no: str
    ) -> dict[str, Any] | None:
        receipt = self.find_receipt(voucher_id, order_no)
        if receipt is None:
            return None
        evidence = dict(receipt.get("证据") or {})
        evidence.update({
            "回执编号": receipt["回执编号"],
            "锁定数量": receipt["锁定数量"],
            "签发时间": receipt["签发时间"],
            "说明": (
                f"预核回执 {receipt['回执编号']} 先于样本更正通知送达采购工作台，"
                f"下达时批次 {receipt['批次编号']} 仍可正常使用"
            ),
        })
        return evidence

    def consume_voucher(self, voucher_id: str, order_no: str) -> tuple[bool, str]:
        """采购订单下达时消费候选提货凭据；重复确认不增加第二份提货量。"""
        voucher = self.docs.get(VOUCHER, voucher_id)
        receipt = self.find_receipt(voucher_id, order_no)
        if voucher is None or receipt is None:
            return False, f"凭据 {voucher_id} 或回执缺失，无法消费"
        if voucher.get("状态") == "已消费" and receipt.get("状态") == "已消费":
            return True, f"凭据 {voucher_id} 已消费，重复确认未增加第二份提货量"
        voucher["状态"] = "已消费"
        receipt["状态"] = "已消费"
        self.docs.put_many([
            (VOUCHER, voucher_id, voucher),
            (RECEIPT, receipt["回执编号"], receipt),
        ])
        return True, (
            f"凭据 {voucher_id} 已消费，回执 {receipt['回执编号']} "
            f"提货量 {receipt['锁定数量']} 计入订单 {order_no}"
        )

    # ---------- 质检更正样本 → 解除回执通知（在途） ----------
    def correct_sample(
        self, sample_id: str, note: str, operator: str
    ) -> tuple[dict[str, Any] | None, str]:
        sample_id = sample_id.strip()
        if not sample_id:
            return None, "样本编号不能为空"
        if sample_id in self.corrected_samples():
            return None, f"样本 {sample_id} 已处于已更正状态"
        correction = {
            "样本编号": sample_id,
            "更正说明": note,
            "负责人": operator or "质检员",
            "更正时间": _now(),
        }
        docs: list[tuple[str, str, dict[str, Any]]] = [
            (CORRECTION, self._next_id(CORRECTION, "COR"), correction)
        ]
        invalidated = 0
        for voucher in self.docs.all(VOUCHER):
            if voucher.get("报告样本") == sample_id and voucher.get("状态") in ("候选", "已选定"):
                voucher["状态"] = "已失效"
                voucher["失效原因"] = f"样本 {sample_id} 已经质检更正：{note}"
                docs.append((VOUCHER, voucher["凭据编号"], voucher))
                invalidated += 1
        revoked = 0
        notified = 0
        msg_base = len(self.docs.all(MESSAGE))
        for receipt in self.docs.all(RECEIPT):
            if (receipt.get("证据") or {}).get("报告样本") != sample_id:
                continue
            if receipt.get("状态") == "有效":
                receipt["状态"] = "已解除"
                receipt["解除原因"] = f"样本 {sample_id} 已经质检更正：{note}"
                docs.append((RECEIPT, receipt["回执编号"], receipt))
                revoked += 1
            if receipt.get("状态") in ("已解除", "已消费"):
                # 已消费：回执先到、更正通知后到，订单留待重新核验
                msg_base += 1
                message_id = f"MSG-{datetime.now():%Y%m%d}-{msg_base:04d}"
                message = {
                    "消息编号": message_id,
                    "类型": "解除回执",
                    "采购单号": receipt["采购单号"],
                    "回执编号": receipt["回执编号"],
                    "凭据编号": receipt["凭据编号"],
                    "批次编号": receipt["批次编号"],
                    "样本编号": sample_id,
                    "内容": (
                        f"质检更正样本 {sample_id}（{note}），"
                        f"预核回执 {receipt['回执编号']}（批次 {receipt['批次编号']}，"
                        f"锁定 {receipt['锁定数量']}）已解除，"
                        f"采购单 {receipt['采购单号']} 该笔留待重新核验"
                    ),
                    "状态": "在途",
                    "创建时间": _now(),
                    "送达时间": "",
                }
                docs.append((MESSAGE, message_id, message))
                notified += 1
        self.docs.put_many(docs)
        summary = {
            "样本编号": sample_id,
            "失效凭据": invalidated,
            "解除回执": revoked,
            "在途通知": notified,
        }
        return summary, (
            f"样本 {sample_id} 已更正：失效凭据 {invalidated} 份，"
            f"解除回执 {revoked} 份，在途通知 {notified} 条"
        )

    # ---------- 采购工作台通知 ----------
    def list_messages(self, order_no: str | None = None) -> list[dict[str, Any]]:
        messages = self.docs.all(MESSAGE)
        if order_no:
            messages = [m for m in messages if m.get("采购单号") == order_no]
        return messages

    def deliver_message(self, message_id: str) -> tuple[dict[str, Any] | None, str]:
        """通知送达采购工作台：订单留待重新核验，回执证据保留备查。"""
        message = self.docs.get(MESSAGE, message_id)
        if message is None:
            return None, f"通知 {message_id} 不存在"
        if message.get("状态") == "已送达":
            return message, f"通知 {message_id} 此前已送达，未重复处理"
        message["状态"] = "已送达"
        message["送达时间"] = _now()
        self.docs.put_many([(MESSAGE, message_id, message)])
        order_no = str(message.get("采购单号", ""))
        with store.edit("purchase"):
            order = store.find_by_field("purchase", "登记编号", order_no)
            if order is not None:
                order["核验状态"] = "待重新核验"
        return message, f"通知 {message_id} 已送达采购工作台，采购单 {order_no} 留待重新核验"

    # ---------- 订单上下文（采购入口） ----------
    def order_context(self, order_no: str) -> dict[str, Any] | None:
        order = store.find_by_field("purchase", "登记编号", order_no)
        if order is None:
            return None
        voucher_id = str(order.get("关联提货凭据") or "").strip()
        voucher = self.docs.get(VOUCHER, voucher_id) if voucher_id else None
        receipt = self.find_receipt(voucher_id, order_no) if voucher_id else None
        return {
            "采购单号": order_no,
            "订单状态": order.get("status"),
            "药材品种": order.get("药材品种"),
            "订购数量": order.get("订购数量"),
            "关联仓储批次": order.get("关联仓储批次") or "",
            "关联提货凭据": voucher_id,
            "核验状态": order.get("核验状态") or "",
            "回执证据": order.get("回执证据") or None,
            "凭据": voucher,
            "回执": receipt,
            "快照编号": (voucher or {}).get("快照编号", ""),
            "消息": self.list_messages(order_no),
        }

    # ---------- 另选（B 批进入订单的唯一途径） ----------
    def reselect(
        self, order_no: str, snap_id: str, voucher_id: str, quantity: Any
    ) -> tuple[dict[str, Any] | None, str]:
        order = store.find_by_field("purchase", "登记编号", order_no)
        if order is None:
            return None, f"采购单 {order_no} 不存在"
        if order.get("status") not in ("草稿", "待确认"):
            return None, f"采购单 {order_no} 已下达或已撤回，不能另选"
        qty = _num(quantity)
        if qty <= 0:
            return None, "申请数量必须大于 0"
        qty = _fmt_qty(qty)
        snap = self.docs.get(SNAPSHOT, snap_id)
        if snap is None:
            return None, f"结果快照 {snap_id} 不存在"
        voucher = self.docs.get(VOUCHER, voucher_id)
        if voucher is None or voucher.get("快照编号") != snap_id:
            return None, f"凭据 {voucher_id} 不属于快照 {snap_id}"
        if voucher.get("状态") != "候选":
            return None, f"凭据 {voucher_id} 状态为{voucher.get('状态')}，不能另选"
        cov = self.coverage(voucher["批次编号"])
        if not cov["可提"]:
            return None, (
                f"批次 {voucher['批次编号']} 当前不可提：{'；'.join(cov['失效原因'])}"
            )
        old_receipt = self.active_receipt_for_order(order_no)
        old_voucher = (
            self.docs.get(VOUCHER, old_receipt["凭据编号"]) if old_receipt else None
        )
        free = _num(cov["可提数量"])
        if old_receipt and old_receipt.get("批次编号") == voucher["批次编号"]:
            free += _num(old_receipt.get("锁定数量"))
        if free < _num(qty):
            return None, (
                f"库存不足：批次 {voucher['批次编号']} 可提 {_fmt_qty(free)}，申请 {qty}"
            )
        docs: list[tuple[str, str, dict[str, Any]]] = []
        if old_receipt:
            old_receipt["状态"] = "已解除"
            old_receipt["解除原因"] = "采购员另选其他批次"
            docs.append((RECEIPT, old_receipt["回执编号"], old_receipt))
        if old_voucher and old_voucher.get("状态") == "已选定":
            old_voucher["状态"] = "候选"
            old_voucher["采购单号"] = ""
            docs.append((VOUCHER, old_voucher["凭据编号"], old_voucher))
        receipt = self._issue_receipt(voucher, order_no, qty, cov)
        voucher["状态"] = "已选定"
        voucher["采购单号"] = order_no
        snap["选定凭据"] = voucher_id
        docs += [
            (RECEIPT, receipt["回执编号"], receipt),
            (VOUCHER, voucher_id, voucher),
            (SNAPSHOT, snap_id, snap),
        ]
        self.docs.put_many(docs)
        self._bind_order(order_no, voucher, qty)
        return receipt, (
            f"已另选批次 {voucher['批次编号']} 并签发回执 {receipt['回执编号']}，"
            "原回执已解除"
        )


pickup_docs = PickupDocStore(store.path)
pickup_service = PickupService(pickup_docs)
