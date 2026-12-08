from dataclasses import dataclass

from huggingface_hub import scan_cache_dir
from huggingface_hub.errors import CacheNotFound

from app.errors import NotFoundError
from app.services.vram_estimate import shard_group_key


@dataclass
class ManagedModel:
    repo_id: str
    size_on_disk: int
    nb_files: int
    last_modified: float
    gguf_files: list[str]
    mmproj_files: list[str]
    file_sizes: dict[str, int]


def _repo_path(revision, file) -> str:  # noqa: ANN001 - cache info types have no public alias
    """The file's path within the repo, e.g. `Q4/model.gguf`. CachedFileInfo.file_name
    is only the basename, which loses the folder `--hf-file` and the Hub need."""
    return file.file_path.relative_to(revision.snapshot_path).as_posix()


def _cached_gguf_sizes(repo) -> dict[str, int]:  # noqa: ANN001 - CachedRepoInfo has no public type alias
    """Map each cached `.gguf` repo path to its on-disk size. Deduped by path
    (a file can appear in several revisions sharing one blob); the largest seen
    size wins, which matches what the badge/dialog should report."""
    sizes: dict[str, int] = {}
    for revision in repo.revisions:
        for file in revision.files:
            if file.file_name.endswith(".gguf"):
                path = _repo_path(revision, file)
                sizes[path] = max(sizes.get(path, 0), file.size_on_disk)
    return sizes


def _gguf_files(names) -> list[str]:  # noqa: ANN001 - any iterable of file names
    """Dedupe, sorted, non-mmproj .gguf filenames (same "mmproj" in lower() substring
    check services/browse.py's _categorize_file uses) - llama-server's `-hf` already
    auto-downloads/attaches a repo's mmproj file on its own (confirmed against real
    `llama-server --help` text: "mmproj is also downloaded automatically if available"),
    so it's never something a config entry's -hf value should point at directly, and
    listing it as a pickable "which file" option in the create-entry UI is just
    confusing noise."""
    return sorted(n for n in names if "mmproj" not in n.lower())


def _mmproj_files(names) -> list[str]:  # noqa: ANN001 - any iterable of file names
    """Dedupe, sorted mmproj filenames - tracked separately from gguf_files above so
    the frontend can tell an already-downloaded mmproj apart from one still worth
    offering, without it polluting the config-entry file picker."""
    return sorted(n for n in names if "mmproj" in n.lower())


def list_managed_models(sort: str = "size", cache_dir: str | None = None) -> list[ManagedModel]:
    try:
        cache_info = scan_cache_dir(cache_dir=cache_dir)
    except CacheNotFound:
        return []
    models = []
    for repo in cache_info.repos:
        if repo.repo_type != "model":
            continue
        sizes = _cached_gguf_sizes(repo)
        models.append(
            ManagedModel(
                repo_id=repo.repo_id,
                size_on_disk=repo.size_on_disk,
                nb_files=repo.nb_files,
                last_modified=repo.last_modified,
                gguf_files=_gguf_files(sizes),
                mmproj_files=_mmproj_files(sizes),
                file_sizes=sizes,
            )
        )
    if sort == "name":
        models.sort(key=lambda m: m.repo_id.lower())
    else:
        models.sort(key=lambda m: m.size_on_disk, reverse=True)
    return models


def _find_repo(cache_info, repo_id: str):  # noqa: ANN001, ANN201 - HFCacheInfo/CachedRepoInfo have no public type alias
    return next(
        (r for r in cache_info.repos if r.repo_id == repo_id and r.repo_type == "model"),
        None,
    )


def delete_managed_model(repo_id: str, cache_dir: str | None = None) -> None:
    try:
        cache_info = scan_cache_dir(cache_dir=cache_dir)
    except CacheNotFound as e:
        raise NotFoundError(f"model '{repo_id}' not found in cache") from e
    repo = _find_repo(cache_info, repo_id)
    if repo is None:
        raise NotFoundError(f"model '{repo_id}' not found in cache")

    revision_hashes = [rev.commit_hash for rev in repo.revisions]
    cache_info.delete_revisions(*revision_hashes).execute()


def delete_managed_model_file(repo_id: str, filename: str, cache_dir: str | None = None) -> None:
    """Delete a single downloaded file (e.g. one GGUF quant) from a repo's cache,
    taking every part of a split GGUF with it, and leaving other files untouched - unlike delete_managed_model, which removes
    the whole repo. huggingface_hub's cache API only deletes whole revisions
    (CachedRevisionInfo.delete_revisions()); multiple quant files normally share one
    revision/commit, so that API can't isolate a single file. This removes the
    file's symlink from every revision that has it, then removes its target blob
    only if no other symlink in the repo's cache still points at it - blobs can be
    shared across revisions/files with byte-identical content.

    If this was the repo's last file, falls back to delete_managed_model so no
    empty repo directory is left behind."""
    try:
        cache_info = scan_cache_dir(cache_dir=cache_dir)
    except CacheNotFound as e:
        raise NotFoundError(f"model '{repo_id}' not found in cache") from e
    repo = _find_repo(cache_info, repo_id)
    if repo is None:
        raise NotFoundError(f"model '{repo_id}' not found in cache")

    files = [(_repo_path(rev, f), f) for rev in repo.revisions for f in rev.files]
    if not any(path == filename for path, _ in files):
        raise NotFoundError(f"file '{filename}' not found in '{repo_id}'")

    group = shard_group_key(filename)
    matching = [f for path, f in files if shard_group_key(path) == group]
    remaining = [f for path, f in files if shard_group_key(path) != group]
    remaining_blobs = {f.blob_path for f in remaining}
    for f in matching:
        f.file_path.unlink(missing_ok=True)
        if f.blob_path not in remaining_blobs:
            f.blob_path.unlink(missing_ok=True)

    if not remaining:
        delete_managed_model(repo_id, cache_dir=cache_dir)
