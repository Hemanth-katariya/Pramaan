"""Loads the YAML configuration (settings, field catalogue, metrics, policy rules, note template)."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = Path(os.environ.get("PRAMAAN_CONFIG_DIR", ROOT / "config"))


def _load(name: str) -> dict:
    with open(CONFIG_DIR / name, encoding="utf-8") as f:
        return yaml.safe_load(f)


@dataclass
class FieldDef:
    id: str
    label: str
    group: str
    kind: str
    unit: str
    criticality: str
    sources: list[str]
    sections: list[str]
    find: list[dict]
    description: str = ""
    periodic: bool = False
    max_lines: int = 1
    max_items: int = 10
    list_stop: list[str] = field(default_factory=list)
    enum_map: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "FieldDef":
        finds = []
        for item in d.get("find", []):
            if isinstance(item, str):
                finds.append({"text": item, "index": 0, "loose": False, "anywhere": False})
            else:
                finds.append({"text": item["text"], "index": item.get("index", 0),
                              "loose": item.get("loose", False), "anywhere": item.get("anywhere", False)})
        return cls(
            id=d["id"], label=d["label"], group=d["group"], kind=d["kind"], unit=d.get("unit", "none"),
            criticality=d.get("criticality", "non_critical"), sources=d.get("sources", []),
            sections=d.get("sections", []), find=finds, description=d.get("description", ""),
            periodic=d.get("periodic", False), max_lines=d.get("max_lines", 1), max_items=d.get("max_items", 10),
            list_stop=d.get("list_stop", []), enum_map={k.lower(): v for k, v in d.get("enum_map", {}).items()},
        )


@dataclass
class Config:
    settings: dict
    fields: list[FieldDef]
    rhp_sections: list[str]
    case_inputs: list[dict]
    metrics: list[dict]
    policy: dict
    template: dict

    @property
    def field_map(self) -> dict[str, FieldDef]:
        return {f.id: f for f in self.fields}

    @property
    def metric_map(self) -> dict[str, dict]:
        return {m["id"]: m for m in self.metrics}

    @property
    def data_dir(self) -> Path:
        p = Path(os.environ.get("PRAMAAN_DATA_DIR", self.settings.get("data_dir", "data")))
        return p if p.is_absolute() else ROOT / p

    def llm_settings(self) -> dict:
        s = dict(self.settings.get("llm", {}))
        s["provider"] = os.environ.get("PRAMAAN_LLM_PROVIDER", s.get("provider", "none"))
        s["region"] = os.environ.get("AWS_REGION", s.get("region", "ap-south-1"))
        if os.environ.get("PRAMAAN_LLM_BUDGET_USD"):
            s["budget_usd"] = float(os.environ["PRAMAAN_LLM_BUDGET_USD"])
        return s

    def hierarchy_rank(self, doc_type: str) -> int:
        return int(self.settings.get("source_hierarchy", {}).get(doc_type, 8))

    def fingerprint(self) -> str:
        """Hash of the extraction-relevant configuration, used to invalidate cached extractions."""
        blob = json.dumps([f.__dict__ for f in self.fields], sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


@lru_cache(maxsize=1)
def load_config() -> Config:
    settings = _load("settings.yaml")
    fdoc = _load("fields.yaml")
    mdoc = _load("metrics.yaml")
    pdoc = _load("policy_rules.yaml")
    tdoc = _load("note_template.yaml")
    return Config(
        settings=settings,
        fields=[FieldDef.from_dict(d) for d in fdoc["fields"]],
        rhp_sections=fdoc.get("rhp_sections", []),
        case_inputs=fdoc.get("case_inputs", []),
        metrics=mdoc["metrics"],
        policy=pdoc,
        template=tdoc,
    )


def json_default(o: Any):
    from decimal import Decimal
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, (set, tuple)):
        return list(o)
    if isinstance(o, Path):
        return str(o)
    raise TypeError(f"not serialisable: {type(o)}")
