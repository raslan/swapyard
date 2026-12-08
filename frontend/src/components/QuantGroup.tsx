import { FileRow } from "@/components/FileRow";
import { shardKey } from "@/lib/shards";
import type { ModelFile } from "@/types/model";

export function QuantGroup({
  files,
  fits,
  recommended,
  fileStatus,
  onDownload,
}: {
  files: ModelFile[];
  fits: boolean;
  recommended: boolean;
  fileStatus: (file: ModelFile) => "none" | "downloading" | "downloaded";
  onDownload: (missing: ModelFile[]) => void;
}) {
  if (files.length === 0) return null;

  // The parts of a split GGUF are useless alone, so they share one row.
  const merged: ModelFile = {
    ...files[0],
    name: shardKey(files[0].name),
    size: files.reduce((sum, f) => sum + f.size, 0),
    isXet: files.some((f) => f.isXet),
  };
  const statuses = files.map(fileStatus);
  const status = statuses.every((s) => s === "downloaded")
    ? "downloaded"
    : statuses.includes("downloading")
      ? "downloading"
      : "none";

  return (
    <FileRow
      file={merged}
      parts={files.length}
      status={status}
      fits={fits}
      recommended={recommended}
      onDownload={() => onDownload(files.filter((f) => fileStatus(f) === "none"))}
    />
  );
}
