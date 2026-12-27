/**
 * 发布中心的状态按浏览器标签页隔离。
 *
 * sessionStorage 本身就是每个标签页独立的。通过“新建发布标签”打开的
 * 页面会带一个新的 workspace 参数，避免浏览器复制标签页时复用旧状态。
 */
const workspaceStorageKey = "sau-publish-workspace-id";
const requestedWorkspace = new URLSearchParams(window.location.search).get(
  "workspace",
);
const hasRequestedWorkspace = Boolean(
  requestedWorkspace && requestedWorkspace.length >= 8,
);

function createWorkspaceId() {
  const current = sessionStorage.getItem(workspaceStorageKey);
  const id = hasRequestedWorkspace
    ? requestedWorkspace!
    : current || crypto.randomUUID();
  sessionStorage.setItem(workspaceStorageKey, id);

  if (hasRequestedWorkspace) {
    const url = new URL(window.location.href);
    url.searchParams.delete("workspace");
    window.history.replaceState({}, "", url.toString());
  }
  return id;
}

const workspaceId = createWorkspaceId();

export function publishWorkspaceKey(name: string) {
  return `sau-publish:${workspaceId}:${name}`;
}

export function readPublishWorkspace(name: string, legacyKey?: string) {
  const key = publishWorkspaceKey(name);
  const value = sessionStorage.getItem(key);
  if (value !== null) return value;
  if (hasRequestedWorkspace) return null;
  return legacyKey ? localStorage.getItem(legacyKey) : null;
}

export function writePublishWorkspace(name: string, value: string) {
  sessionStorage.setItem(publishWorkspaceKey(name), value);
}

export function removePublishWorkspace(name: string) {
  sessionStorage.removeItem(publishWorkspaceKey(name));
}

export function openNewPublishWorkspace() {
  const url = new URL("/publish", window.location.origin);
  url.searchParams.set("workspace", crypto.randomUUID());
  window.open(url.toString(), "_blank", "noopener,noreferrer");
}
