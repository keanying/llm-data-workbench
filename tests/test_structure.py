"""项目结构与配置：配置分层叠加、所有模块能导入、层与层之间只往下依赖、命令行和接口都挂上了。不连数据库、不调模型。

    python -m pytest -q tests
"""
import ast
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PKG = ROOT / "workbench"

from workbench import config  # noqa: E402


def modules():
    for f in sorted(PKG.rglob("*.py")):
        yield ".".join(f.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__"), f


def test_config_layers(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text("mysql:\n  host: db.example\n  password: ''\nllm:\n  model: m1\npaths:\n  out_dir: result\n", encoding="utf-8")
    (tmp_path / "config.local.yaml").write_text("mysql:\n  password: from-local\n", encoding="utf-8")
    monkeypatch.setenv("ARK_API_KEY", "k-from-env")
    monkeypatch.setenv("MYSQL_PORT", "3307")
    monkeypatch.setenv("CITIES", "北京市,上海市")
    s = config.load(tmp_path / "config.yaml")
    assert s.mysql.host == "db.example" and s.mysql.password == "from-local" and s.mysql.port == 3307
    assert s.llm.model == "m1" and s.llm.api_key == "k-from-env" and s.llm.timeout_s == 60  # 没写的项用默认值
    assert s.poi_review.cities == ["北京市", "上海市"]
    assert s.path("out_dir") == (tmp_path / "result").resolve()
    assert s.get("tables.scenic") == "pft_ai_dim_prd_scenic_base_yr_f"


def test_repo_config_has_no_secrets():
    s = config.load(ROOT / "config.yaml")
    raw = (ROOT / "config.yaml").read_text(encoding="utf-8")
    assert "password: \"\"" in raw and "api_key: \"\"" in raw
    assert set(s) == set(config.DEFAULTS), "config.yaml 的段和 config.DEFAULTS 不一致"


def test_all_modules_import():
    for name, _ in modules():
        importlib.import_module(name)


# 层：越往下越基础，只能依赖同层或更下层
LAYER = {"config": 0, "core": 1, "repositories": 2, "services": 3, "api": 4, "cli": 5}


def layer_of(mod):
    parts = mod.split(".")
    return LAYER.get(parts[1]) if len(parts) > 1 else None


def test_layers_only_depend_downwards():
    bad = []
    for name, f in modules():
        me = layer_of(name)
        if me is None:
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            targets = []
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("workbench"):
                targets = [node.module + "." + a.name for a in node.names] if node.module == "workbench" else [node.module]
            elif isinstance(node, ast.Import):
                targets = [a.name for a in node.names if a.name.startswith("workbench")]
            for t in targets:
                other = layer_of(t)
                if other is not None and other > me:
                    bad.append(f"{name} → {t}")
    assert not bad, "下层依赖了上层：\n" + "\n".join(bad)


def test_cli_commands_resolve():
    from workbench import cli
    for name, (mod, fn, _) in cli.COMMANDS.items():
        assert callable(getattr(importlib.import_module(mod), fn)), name


def test_app_mounts_all_routes():
    from workbench.api import app as app_mod
    args = app_mod.build_parser().parse_args([])
    args.pattern = []
    app = app_mod.create_app(args)
    paths = {r.path for r in app.routes}
    for p in ("/", "/api/health", "/api/rpc/{method}", "/api/overview", "/api/images", "/api/jobs", "/api/cs/start", "/api/td/list",
              "/api/label/list", "/api/label/export", "/api/label/field-guide", "/api/settings", "/web"):
        assert p in paths, p


def test_watermark_keys_match_generators():
    """水印 key 的算法要和各生成器断点用的 key 一致，否则清理 / 补水印对不上。"""
    from workbench.repositories import watermark as wm
    assert wm.key_from_source("cs_rewrite", {"dialogue_id": "ctrip_qa_1", "variant": 2}) == "ctrip_qa_1|2"
    assert wm.key_from_source("cs_expand", {"scenic_id": "S1", "topic": "ticket", "variant": 1}) == "S1|ticket|1"
    assert wm.key_from_source("cs_expand", {"scenic_id": "S1", "topic": "culture", "knowledge": {"unit_id": "U9"}, "variant": 3}) == "S1|culture@U9|3"
    assert wm.key_from_source("guide_eval", {"unit_id": "scenic:S1", "variant": 1}) == "scenic:S1|1"
    src = wm.stamp({}, "guide_narr", "scenic:S1|4", "run-1")
    assert wm.key_from_source("guide_narr", src) == "scenic:S1|4" and src["watermark"]["run_id"] == "run-1"
    assert wm.key_from_source("cs_rewrite", {"dialogue_id": "x"}) is None  # 认不出的不乱补
