"""可提库存筛选与预核回执的端到端校验脚本。

直接调用领域服务（不依赖 pytest/httpx），用临时 SQLite 库跑通完整故事线：
  1. 按样本筛选可提库存，候选提货凭据分页读取同一份结果快照；
  2. 采购员提交所选 A 批实物，拿到足量预核回执并用来申请下达；
  3. 重复采购确认不增加第二份提货量；
  4. 下达订单消费候选提货凭据，订单留下 A 批仍可使用的证据；
  5. B 批补齐数据后只出现在新筛选里，旧快照重开仍保留原选 A；
  6. 质检更正 A 的样本：解除回执通知先在途，送达后订单留待重新核验；
  7. 同品种同标准不同样本的报告不能借给别批；
  8. B 批只有经另选才进入订单。

运行：.venv/bin/python tests/test_pickup_flow.py
"""
from __future__ import annotations

import os
import sys
import tempfile

# 必须在导入 app 之前指定独立数据库，避免污染运行数据
os.environ["WORKBENCH_DB"] = os.path.join(
    tempfile.mkdtemp(prefix="pickup-test-"), "test.sqlite3")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import service_for  # noqa: E402
from app.services.pickup import pickup_service  # noqa: E402

CHECKS = []


def check(label: str, condition: bool, detail: str = "") -> None:
    CHECKS.append((label, condition, detail))
    mark = "✓" if condition else "✗"
    print(f"  {mark} {label}" + (f" —— {detail}" if detail else ""))


def action(module: str, entry_id: int, act: str):
    return service_for(module).run_action(entry_id, act)


def main() -> int:
    purchase = service_for("purchase")
    warehouse = service_for("warehouse")

    print("一、按样本筛选可提库存（结果快照 + 分页）")
    snap = pickup_service.create_search({}, size=1)
    snap_id = snap["快照编号"]
    check("筛选生成结果快照", snap_id.startswith("SNP-"), snap_id)
    check("可提候选为 A(WARE-001) 与 WARE-002 两批", snap["总数"] == 2,
          f"总数={snap['总数']}")

    page1 = pickup_service.list_candidates(snap_id, 1, 1)
    page2 = pickup_service.list_candidates(snap_id, 2, 1)
    check("第 1 页为 A 批 WARE-001", page1["items"][0]["批次编号"] == "WARE-001")
    check("第 2 页为 WARE-002", page2["items"][0]["批次编号"] == "WARE-002")
    check("跨页共用同一次结果依据", page1["快照编号"] == page2["快照编号"] == snap_id)

    by_sample = pickup_service.create_search({"样本编号": "SAMP-001"}, size=10)
    sample_page = pickup_service.list_candidates(by_sample["快照编号"], 1, 10)
    check("按样本 SAMP-001 只检索到覆盖它的 A 批",
          [i["批次编号"] for i in sample_page["items"]] == ["WARE-001"])
    check("待确认的 B 批(WARE-003)不在候选中",
          all(i["批次编号"] != "WARE-003" for i in sample_page["items"]))

    voucher_a = page1["items"][0]["凭据编号"]

    print("二、提交所选 A 批实物 → 足量预核回执（幂等）")
    order, missing = purchase.create_entry({
        "采购商": "测试采购商-甲", "药材品种": "党参片", "订购数量": "100",
        "交货日期": "2026-12-20", "登记编号": "PURC-T01", "负责人": "采购-赵四",
    })
    check("登记采购草稿 PURC-T01", order is not None and not missing,
          order.get("登记编号") if order else str(missing))

    receipt, msg = pickup_service.submit_selection(snap_id, voucher_a, "PURC-T01", 100)
    check("签发足量预核回执", receipt is not None and receipt["状态"] == "有效", msg)
    check("回执锁定数量为所选实际数量 100", receipt["锁定数量"] == 100)
    check("回执证据记录报告与样本",
          receipt["证据"]["报告编号"] == "QUAL-001" and receipt["证据"]["报告样本"] == "SAMP-001")

    again, msg2 = pickup_service.submit_selection(snap_id, voucher_a, "PURC-T01", 100)
    check("重复采购确认返回同一份回执", again["回执编号"] == receipt["回执编号"], msg2)
    check("重复确认不增加第二份提货量",
          pickup_service.available_qty("WARE-001") == 325,
          f"可提={pickup_service.available_qty('WARE-001')}")

    changed, msg3 = pickup_service.submit_selection(snap_id, voucher_a, "PURC-T01", 150)
    check("同一回执不能改数量", changed is None and "同一采购单" in msg3, msg3)

    over, msg4 = pickup_service.submit_selection(snap_id, page2["items"][0]["凭据编号"], "PURC-T01", 50)
    check("已绑定回执的采购单不能再选别批（须走另选）", over is None and "另选" in msg4, msg4)

    bound = purchase.get_entry(order["id"])
    check("采购单已绑定 A 批与原凭据",
          bound.get("关联仓储批次") == "WARE-001" and bound.get("关联提货凭据") == voucher_a)
    check("订单数量同步为所选实际数量", bound.get("订购数量") == 100)

    print("三、下达订单：消费候选提货凭据，留下 A 批可用证据")
    placed, msg5 = action("purchase", order["id"], "下达订单")
    check("下达订单成功", placed is not None and placed["status"] == "已确认", msg5)
    check("下达时消费候选提货凭据",
          pickup_service.get_voucher(voucher_a)["状态"] == "已消费")
    check("回执同步转为已消费",
          pickup_service.find_receipt(voucher_a, "PURC-T01")["状态"] == "已消费")
    check("订单显示 A 批仍可使用的证据",
          placed.get("回执证据", {}).get("批次编号") == "WARE-001"
          and placed.get("核验状态") == "已核验",
          placed.get("回执证据", {}).get("说明", ""))

    replay, msg6 = action("purchase", order["id"], "下达订单")
    check("重复下达不增加第二份提货量",
          replay is not None and pickup_service.available_qty("WARE-001") == 325, msg6)

    print("四、B 批补齐数据：只进新筛选，不进旧快照")
    for module, entry_id, act in [
        ("seed_source", 3, "登记种源"), ("plot", 3, "登记地块"),
        ("harvest", 3, "登记采收"), ("processing", 3, "登记加工"),
        ("quality_test", 3, "提交检测"), ("warehouse", 3, "登记入库"),
    ]:
        entry, message = action(module, entry_id, act)
        assert entry is not None, f"补齐 B 批数据失败：{module} {act} -> {message}"
    check("B 批 WARE-003 已确认入库",
          warehouse.get_entry(3)["status"] == "已确认")

    old_page = pickup_service.list_candidates(snap_id, 1, 10)
    check("旧快照（同一次结果依据）不包含 B 批",
          all(i["批次编号"] != "WARE-003" for i in old_page["items"]))
    new_snap = pickup_service.create_search({}, size=10)
    new_items = pickup_service.list_candidates(new_snap["快照编号"], 1, 10)["items"]
    check("新筛选能看到补齐数据的 B 批",
          any(i["批次编号"] == "WARE-003" for i in new_items))

    print("五、质检更正 A 的样本：解除通知先在途，送达后留待重新核验")
    summary, msg7 = pickup_service.correct_sample("SAMP-001", "农残复检临界，原样本结果作废", "质检员-刘芳")
    check("更正样本生成在途通知", summary is not None and summary["在途通知"] == 1, msg7)

    ctx = pickup_service.order_context("PURC-T01")
    check("通知未送达前订单仍显示 A 批可用证据",
          ctx["核验状态"] == "已核验" and ctx["回执证据"]["批次编号"] == "WARE-001")
    check("解除回执的消息还未送到采购工作台",
          ctx["消息"] and ctx["消息"][0]["状态"] == "在途")

    reopened = pickup_service.reopen_search(snap_id)
    original = [i for i in reopened["候选"] if i["凭据编号"] == reopened["原选凭据"]]
    check("重开旧候选保留原选 A 的凭据", reopened["原选凭据"] == voucher_a and len(original) == 1)
    check("失效项目有说明，不悄悄指向下一批",
          original[0]["失效说明"].startswith("凭据已随订单下达消费")
          or "更正" in original[0]["失效说明"],
          original[0]["失效说明"])
    check("重开结果里仍然没有 B 批",
          all(i["批次编号"] != "WARE-003" for i in reopened["候选"]))

    delivered, msg8 = pickup_service.deliver_message(ctx["消息"][0]["消息编号"])
    check("通知送达后订单留待重新核验",
          pickup_service.order_context("PURC-T01")["核验状态"] == "待重新核验", msg8)
    check("重开原申请仍能查到 A 与原凭据，B 未进入订单",
          pickup_service.order_context("PURC-T01")["关联仓储批次"] == "WARE-001"
          and pickup_service.order_context("PURC-T01")["关联提货凭据"] == voucher_a)

    print("六、回执先到、更正后到的未下达单：下达被拦，留待重新核验")
    order2, _ = purchase.create_entry({
        "采购商": "测试采购商-乙", "药材品种": "黄芪段", "订购数量": "30",
        "交货日期": "2026-12-25", "登记编号": "PURC-T02", "负责人": "采购-钱五",
    })
    snap2 = pickup_service.create_search({"样本编号": "SAMP-002"}, size=10)
    voucher_b2 = pickup_service.list_candidates(snap2["快照编号"], 1, 10)["items"][0]["凭据编号"]
    receipt2, _ = pickup_service.submit_selection(snap2["快照编号"], voucher_b2, "PURC-T02", 30)
    check("PURC-T02 拿到 WARE-002 预核回执", receipt2 is not None and receipt2["状态"] == "有效")

    summary2, _ = pickup_service.correct_sample("SAMP-002", "含量测定样本混淆，重新抽样", "质检员-刘芳")
    check("更正后回执解除、通知在途",
          summary2["解除回执"] == 1 and summary2["在途通知"] == 1)
    blocked, msg9 = action("purchase", order2["id"], "下达订单")
    check("回执已解除的订单下达被拦截", blocked is None and "留待重新核验" in msg9, msg9)
    msg_list = pickup_service.list_messages("PURC-T02")
    pickup_service.deliver_message(msg_list[0]["消息编号"])
    check("送达后 PURC-T02 留待重新核验",
          pickup_service.order_context("PURC-T02")["核验状态"] == "待重新核验")

    print("七、同品种同标准不同样本的报告不能借给别批")
    borrow, miss = warehouse.create_entry({
        "批次编号": "WARE-009", "入库数量": "50", "仓储条件": "常温库",
        "覆盖样本": "SAMP-009", "登记编号": "WARE-009", "负责人": "库管-陈大伟",
        "关联检测报告": "QUAL-002",
    })
    check("登记借用他批报告的 WARE-009", borrow is not None and not miss)
    confirmed, _ = action("warehouse", borrow["id"], "登记入库")
    check("WARE-009 入库确认", confirmed is not None and confirmed["status"] == "已确认")
    cov = pickup_service.coverage("WARE-009")
    check("借用他批样本的报告判为未覆盖实物",
          not cov["可提"] and any("不能借用" in r for r in cov["失效原因"]),
          "；".join(cov["失效原因"]))
    snap3 = pickup_service.create_search({}, size=20)
    items3 = pickup_service.list_candidates(snap3["快照编号"], 1, 20)["items"]
    check("WARE-009 不会出现在可提候选中",
          all(i["批次编号"] != "WARE-009" for i in items3))

    print("八、B 批只有经另选才进入订单")
    order3, _ = purchase.create_entry({
        "采购商": "测试采购商-丙", "药材品种": "当归全归", "订购数量": "20",
        "交货日期": "2026-12-30", "登记编号": "PURC-T03", "负责人": "采购-孙六",
    })
    ctx3 = pickup_service.order_context("PURC-T03")
    check("新订单未绑定任何凭据，B 批不会自动进入",
          ctx3["关联提货凭据"] == "" and ctx3["关联仓储批次"] == "")
    b_voucher = next(i for i in new_items if i["批次编号"] == "WARE-003")
    receipt3, msg10 = pickup_service.reselect(
        "PURC-T03", new_snap["快照编号"], b_voucher["凭据编号"], 20)
    check("另选 B 批并签发回执", receipt3 is not None and receipt3["批次编号"] == "WARE-003", msg10)
    placed3, msg11 = action("purchase", order3["id"], "下达订单")
    check("另选后下达成功，B 批凭据被消费",
          placed3 is not None
          and pickup_service.get_voucher(b_voucher["凭据编号"])["状态"] == "已消费", msg11)

    failed = [item for item in CHECKS if not item[1]]
    print(f"\n结果：{len(CHECKS) - len(failed)}/{len(CHECKS)} 项通过")
    if failed:
        for label, _, detail in failed:
            print(f"  未通过：{label} {detail}")
        return 1
    print("全部校验通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
