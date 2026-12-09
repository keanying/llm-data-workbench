"""景区用户问答明细表 ods_opr_scenic_qa_detail_di：建表语句、ZIP / CSV 逐行读取（新格式 + 旧格式自动转换）、坏行跳过、旧表升级。"""
import zipfile

from workbench.services.importers import import_scenic_qa as Q

HEAD = "scenic_id,scenic_name,channel,ask_url,qa_id,an_id,qa_type,qa_content,qa_time,create_time,update_time,travel_date\n"
ROWS = [
    'S1,甲景区,ctrip,https://you.ctrip.com/asks/detail?askId=100,100,,question,能停留多久？,2026-10-02 13:20:21,2026-12-09 15:56:09,2026-12-09 15:56:09,2026-10-02',
    'S1,甲景区,ctrip,https://you.ctrip.com/asks/detail?askId=100,100,200,answer,"不限时\n建议 1 到 3 小时",2026-10-03 12:24:19,,,',
    'S1,甲景区,ctrip,https://you.ctrip.com/asks/detail?askId=100,100,,answer,回答没有回答ID,2026-10-03 12:24:19,,,2026-10-03',
    ',无景区,ctrip,,300,301,answer,缺主键,2026-10-03 12:24:19,,,2026-10-03',
    'S1,甲景区,ctrip,,400,,comment,不认识的类型,2026-10-03 12:24:19,,,2026-10-03',
]
OLD_HEAD = "scenic_id,scenic_name,channel,ask_url,qa_id,qa_type,qa_content,qa_time,create_time,update_time,travel_date\n"
OLD_ROWS = [  # 旧格式：回答行 qa_id 是 replyId，靠 ask_url 里的 askId 对提问
    'S1,甲景区,ctrip,https://you.ctrip.com/asks/detail?askId=100,100,question,能停留多久？,2026-10-02 13:20:21,,,2026-10-02',
    'S1,甲景区,ctrip,https://you.ctrip.com/asks/detail?askId=100,200,answer,不限时,2026-10-03 12:24:19,,,',
    'S1,甲景区,ctrip,,201,answer,链接里没有 askId,2026-10-03 12:24:19,,,',
]


def test_ddl_follows_given_schema():
    d = Q.DDL
    assert "ods_opr_scenic_qa_detail_di" in d and "PRIMARY KEY (scenic_id, channel, qa_id, qa_type, an_id)" in d
    assert "qa_id VARCHAR(64) NOT NULL" in d and "an_id VARCHAR(64) NOT NULL DEFAULT ''" in d
    assert "KEY idx_qa_id (qa_id)" in d and "KEY idx_scenic_qa (scenic_id, qa_id)" in d and "idx_ask_url" not in d
    assert "travel_date DATE NOT NULL" in d and "ON UPDATE CURRENT_TIMESTAMP" in d and "utf8mb4_general_ci" in d
    assert "question-提问,answer-回答" in d and "景区用户问答明细表（ODS层）" in d


def test_iter_rows_zip_and_csv(tmp_path):
    text = HEAD + "\n".join(ROWS) + "\n"
    z = tmp_path / "qa.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("ods_opr_scenic_qa_detail_di.csv", "﻿" + text)
    c = tmp_path / "qa.csv"
    c.write_text(text, encoding="utf-8")
    for p in (z, c):
        bad = {}
        rows = list(Q.iter_rows(p, bad))
        assert [(r["qa_id"], r["an_id"], r["qa_type"]) for r in rows] == [("100", "", "question"), ("100", "200", "answer")]
        assert rows[1]["qa_content"] == "不限时\n建议 1 到 3 小时"  # 正文里的换行保留
        assert rows[1]["travel_date"] == "2026-10-03" and rows[1]["create_time"] is None  # 没给分区日期取 qa_time 的日期；时间交给库默认
        assert bad == {"回答缺 an_id": 1, "缺主键": 1, "qa_type 不认识": 1}


def test_iter_rows_converts_old_format(tmp_path):
    c = tmp_path / "old.csv"
    c.write_text(OLD_HEAD + "\n".join(OLD_ROWS) + "\n", encoding="utf-8")
    bad = {}
    rows = list(Q.iter_rows(c, bad))
    assert [(r["qa_id"], r["an_id"], r["qa_type"]) for r in rows] == [("100", "", "question"), ("100", "200", "answer")]
    assert bad == {"缺主键": 1}


def test_upgrade_drops_old_table_only():
    class Cur:
        def __init__(self, counts):
            self.counts, self.sql = list(counts), []

        def execute(self, sql, args=None):
            self.sql.append(sql)

        def fetchone(self):
            return (self.counts.pop(0),)
    old = Cur([11, 0])  # 表在、没有 an_id 列 → 删
    assert Q.upgrade(old) and old.sql[-1].startswith("DROP TABLE")
    new = Cur([12, 1])  # 已是新结构
    assert not Q.upgrade(new) and not any(s.startswith("DROP") for s in new.sql)
    none = Cur([0])  # 表不存在
    assert not Q.upgrade(none) and len(none.sql) == 1


def test_write_batches_and_default_time():
    class Cur:
        def __init__(self):
            self.calls = []

        def executemany(self, sql, rows):
            self.calls.append((sql, rows))
    cur, commits = Cur(), []
    rows = ({c: (str(i) if c in ("qa_id",) else "x") for c in Q.NAMES} for i in range(5))
    assert Q.write(cur, rows, batch=2, commit=lambda: commits.append(1)) == 5
    assert [len(r) for _, r in cur.calls] == [2, 2, 1] and len(commits) == 3
    sql = cur.calls[0][0]
    assert "COALESCE(%s,CURRENT_TIMESTAMP)" in sql and "ON DUPLICATE KEY UPDATE" in sql and "create_time=VALUES" not in sql
