"""Split GGUFs stored in per-quant subfolders, including engram shards."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.services.browse import ModelFile, list_gguf_files
from app.services.config import normalize_config_entries
from app.services.manage import delete_managed_model_file, list_managed_models
from app.services.model_entry import build_minimal_entry
from app.services.vram_estimate import compute_vram_estimate

REPO = "org/model-GGUF"
Q4 = ["Q4/m-Q4-00001-of-00002.gguf", "Q4/m-Q4-00002-of-00002.gguf"]
Q8 = ["Q8/m-Q8-00001-of-00002.gguf", "Q8/m-Q8-00002-of-00002.gguf"]


@pytest.fixture
def sharded_cache(tmp_path: Path) -> Path:
    """Hand-built HF cache layout (blobs + snapshot symlinks), no network."""
    repo = tmp_path / "models--org--model-GGUF"
    commit = "a" * 40
    (repo / "blobs").mkdir(parents=True)
    (repo / "refs").mkdir()
    (repo / "refs" / "main").write_text(commit)
    for i, name in enumerate(Q4 + Q8):
        blob = repo / "blobs" / f"blob{i}"
        blob.write_bytes(b"x" * (i + 1))
        link = repo / "snapshots" / commit / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(blob)
    return tmp_path


def test_listing_keeps_subfolder_paths(sharded_cache: Path):
    [model] = list_managed_models(cache_dir=str(sharded_cache))

    assert model.gguf_files == Q4 + Q8
    assert model.file_sizes[Q4[1]] == 2


def test_deleting_any_shard_deletes_the_whole_quant(sharded_cache: Path):
    delete_managed_model_file(REPO, Q4[1], cache_dir=str(sharded_cache))

    [model] = list_managed_models(cache_dir=str(sharded_cache))
    assert model.gguf_files == Q8


def test_normalize_pins_the_first_shard_of_a_split_quant():
    content = "models:\n  m:\n    cmd: llama-server -hf org/model-GGUF:Q4\n"
    downloads = {REPO: {"gguf": Q4 + Q8, "mmproj": []}}

    new_content, _ = normalize_config_entries(content, downloads)

    assert f"--hf-file {Q4[0]}" in new_content


@patch("app.services.browse.HfApi")
def test_listing_marks_shards_that_are_engram_tables(mock_api):
    sizes = {Q4[0]: 100, Q4[1]: 40, "engram/m-engram-IQ4.gguf_file": 40}
    mock_api.return_value.model_info.return_value = SimpleNamespace(
        siblings=[SimpleNamespace(rfilename=n, size=s) for n, s in sizes.items()]
    )

    files = list_gguf_files(REPO)

    assert {f.name: f.is_engram for f in files} == {Q4[0]: False, Q4[1]: True}


@patch("app.services.vram_estimate.list_gguf_files")
def test_vram_estimate_leaves_out_the_engram_shard(mock_list_files):
    mock_list_files.return_value = [
        ModelFile(name=Q4[0], size=100, category="gguf"),
        ModelFile(name=Q4[1], size=40, category="gguf", is_engram=True),
    ]

    [estimate] = compute_vram_estimate(REPO)

    assert estimate.weight_bytes == 100
    assert estimate.files == Q4


def test_engram_entry_keeps_table_on_cpu_with_fit_off_and_explicit_context():
    cmd = build_minimal_entry(REPO, Q4[0], engram=True)["cmd"]

    for line in (
        "--fit off",
        "-ngl 99",
        "--ctx-size 65536",
        "--load-mode mmap",
        "--lazy-mode on",
        "-ot per_layer_token_embd=CPU",
    ):
        assert f"{line}\n" in cmd
    assert "--fit on" not in cmd


def test_engram_entry_respects_a_chosen_context_size():
    cmd = build_minimal_entry(REPO, Q4[0], engram=True, context_size=262144)["cmd"]

    assert "--ctx-size 262144\n" in cmd
    assert "65536" not in cmd
