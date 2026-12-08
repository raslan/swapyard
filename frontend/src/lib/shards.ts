// Split GGUFs are named <name>-00001-of-00002.gguf and only make sense as a set.
const SHARD_SUFFIX = /-\d{5}-of-\d{5}(?=\.gguf$)/i;

export function shardKey(filename: string): string {
  return filename.replace(SHARD_SUFFIX, "");
}

/** One array per model, parts in order, so `group[0]` is what llama.cpp loads. */
export function groupShards(filenames: string[]): string[][] {
  const groups = new Map<string, string[]>();
  for (const name of [...filenames].sort()) {
    const key = shardKey(name);
    groups.set(key, [...(groups.get(key) ?? []), name]);
  }
  return [...groups.values()];
}
