import type { PublishItem } from "./api";
import type { AudioEdit } from "./audio-edit";

export interface PublishFlow {
  step: 1 | 2 | 3;
  download: {
    id: string;
    title: string;
    description: string;
    tags: string[];
  } | null;
  inputs: PublishItem[];
  jobs: { materialId: number; taskId: string }[];
  visual: boolean;
  audio: AudioEdit | null;
}
export function emptyFlow(): PublishFlow {
  return {
    step: 1,
    download: null,
    inputs: [],
    jobs: [],
    visual: false,
    audio: null,
  };
}
export function restoreFlow(raw: string | null): PublishFlow {
  try {
    const data = JSON.parse(raw || "null");
    if (
      !data ||
      ![1, 2, 3].includes(data.step) ||
      !Array.isArray(data.inputs) ||
      !Array.isArray(data.jobs)
    )
      return emptyFlow();
    if (
      data.inputs.some(
        (item: PublishItem) =>
          !Number.isSafeInteger(item.material_id) || item.material_id <= 0,
      )
    )
      return emptyFlow();
    if (
      data.jobs.some(
        (job: { materialId: number; taskId: string }) =>
          !Number.isSafeInteger(job.materialId) ||
          typeof job.taskId !== "string",
      )
    )
      return emptyFlow();
    if (
      data.download &&
      (typeof data.download.id !== "string" ||
        typeof data.download.title !== "string" ||
        !Array.isArray(data.download.tags))
    )
      return emptyFlow();
    return { ...emptyFlow(), ...data };
  } catch {
    return emptyFlow();
  }
}
