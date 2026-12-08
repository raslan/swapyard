import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CreateConfigEntryDialog } from "@/components/CreateConfigEntryDialog";
import { QuantGroup } from "@/components/QuantGroup";
import { TooltipProvider } from "@/components/ui/tooltip";
import * as api from "@/lib/api";
import { formatQuantLabel } from "@/lib/format";
import { groupShards } from "@/lib/shards";

afterEach(() => vi.restoreAllMocks());

const parts = ["Q4/m-Q4-00001-of-00002.gguf", "Q4/m-Q4-00002-of-00002.gguf"];
const files = parts.map((name) => ({ name, size: 1024 ** 3, category: "gguf" as const, isXet: false }));

describe("split GGUFs", () => {
  it("groups parts of one model, first part first", () => {
    expect(groupShards([parts[1], "m-Q8.gguf", parts[0]])).toEqual([parts, ["m-Q8.gguf"]]);
  });

  it("labels a part by its quant, not its part number", () => {
    expect(formatQuantLabel(parts[0])).toBe("Q4");
  });

  it("shows one row with the total size and downloads only the missing parts", async () => {
    const onDownload = vi.fn();
    render(
      <QuantGroup
        files={files}
        fits={false}
        recommended={false}
        fileStatus={(f) => (f.name === parts[0] ? "downloaded" : "none")}
        onDownload={onDownload}
      />,
    );

    expect(screen.getByText(/2\.0 GB/)).toHaveTextContent("2 parts");
    await userEvent.click(screen.getByRole("button", { name: /download/i }));

    expect(onDownload).toHaveBeenCalledWith([files[1]]);
  });

  it("creates an entry from the first part and flags engram models", async () => {
    vi.spyOn(api, "getConfigFlags").mockResolvedValue([]);
    vi.spyOn(api, "getModelDetail").mockResolvedValue({
      repoId: "org/model",
      author: "org",
      downloads: 0,
      likes: 0,
      readme: "",
      files: [files[0], { ...files[1], isEngram: true }],
      contextLength: null,
      recommendedSamplerParams: null,
    });
    const create = vi.spyOn(api, "createConfigEntry").mockResolvedValue({ status: "ok", logs: null });
    render(
      <TooltipProvider>
        <CreateConfigEntryDialog
          model={{
            repoId: "org/model",
            sizeOnDisk: 1,
            nbFiles: 2,
            lastModified: 0,
            ggufFiles: parts,
            mmprojFiles: [],
            fileSizes: {},
            configEntries: [],
          }}
        />
      </TooltipProvider>,
    );

    await userEvent.click(screen.getByRole("button", { name: /create config entry/i }));
    expect(screen.queryByRole("combobox", { name: "GGUF file" })).not.toBeInTheDocument();
    expect(await screen.findByText(/engram table/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(create).toHaveBeenCalledWith("org/model", parts[0], "model", expect.objectContaining({ engram: true }));
  });
});
