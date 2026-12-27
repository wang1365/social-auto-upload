import type { PublishItem } from "./api";

export interface Draft {
  items: PublishItem[];
  account_ids: number[];
  request_key: string;
  /** 只暂存草稿，由人工检查后手动发布（小红书/抖音/快手） */
  draft_only: boolean;
}
export const emptyDraft = (): Draft => ({
  items: [],
  account_ids: [],
  request_key: crypto.randomUUID(),
  draft_only: false,
});
export function restoreDraft(raw: string | null): Draft {
  try {
    const value = JSON.parse(raw || "null");
    if (
      !value ||
      !Array.isArray(value.items) ||
      !Array.isArray(value.account_ids)
    )
      return emptyDraft();
    const ids = new Set<number>();
    const items = value.items
      .filter((item: PublishItem) => {
        if (
          !Number.isInteger(item.material_id) ||
          ids.has(item.material_id) ||
          typeof item.title !== "string" ||
          typeof item.description !== "string" ||
          !Array.isArray(item.tags)
        )
          return false;
        ids.add(item.material_id);
        return true;
      })
      .slice(0, 100);
    return {
      items,
      account_ids: [
        ...new Set<number>(value.account_ids.filter(Number.isInteger)),
      ],
      request_key:
        typeof value.request_key === "string" && value.request_key.length >= 8
          ? value.request_key
          : crypto.randomUUID(),
      draft_only: value.draft_only === true,
    };
  } catch {
    return emptyDraft();
  }
}
export function fillItems(
  items: PublishItem[],
  values: { title?: string; description?: string; tags?: string[] },
) {
  return items.map((item) => ({
    ...item,
    ...values,
    tags: values.tags ? [...values.tags] : item.tags,
  }));
}
/**
 * 账号关联的话题追加到每条素材，去重且不覆盖已有内容。
 * 返回受影响的条数，0 表示无需提示。
 */
export function appendTags(items: PublishItem[], tags: string[]) {
  const extra = [...new Set(tags.map((tag) => tag.trim().replace(/^#+/, "")))]
    .filter(Boolean)
    .filter((tag) => !items.every((item) => item.tags.includes(tag)));
  let touched = 0;
  for (const item of items) {
    const added = extra.filter((tag) => !item.tags.includes(tag));
    if (!added.length) continue;
    item.tags = [...item.tags, ...added];
    touched++;
  }
  return { count: touched, tags: extra };
}
