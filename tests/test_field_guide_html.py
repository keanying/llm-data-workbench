"""字段手册单页 HTML：页面代码取自工作台、数据和样例图内嵌、不依赖外网。"""
import json
import re

from workbench.services.labeling import field_guide, field_guide_html


def test_render_self_contained():
    h = field_guide_html.render()
    assert "function FieldGuidePage" in h and "function FieldTip" in h and ".fg-json" in h and "window.FG_STANDALONE = true" in h
    assert "const PAGES" not in h  # 只取字段手册那一段
    assert not re.search(r"<(script|link)[^>]+(src|href)=", h)  # 没有外部脚本 / 样式
    payload = re.search(r'<script type="application/json" id="fg-data">(.*?)</script>', h, re.S).group(1)
    d = json.loads(payload)
    assert set(d["samples"]) == set(field_guide.build()["samples"]) and d["images"]
    assert all(v.startswith("data:image/") for v in d["images"].values())


def test_cli_registered(tmp_path):
    from workbench import cli
    assert cli.COMMANDS["field-guide"][0] == "workbench.services.labeling.field_guide_html"
    out = tmp_path / "fg.html"
    assert field_guide_html.main(["-o", str(out)]) == 0 and out.stat().st_size > 100_000
