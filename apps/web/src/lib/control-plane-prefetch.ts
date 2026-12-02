import { fetchEvidenceList } from "@/lib/api";
import {
  fetchAiStatus,
  fetchApiKeys,
  fetchMcpStatus,
  fetchMyProfile,
  fetchUsage,
} from "@/lib/control-plane-api";
import { deskCacheFresh, writeDeskCache } from "@/lib/desk-cache";

export const CONTROL_PLANE_FRESH_MS = 45_000;

const KEYS_CACHE_KEY = "control-plane:keys";
const USAGE_CACHE_KEY = "control-plane:usage";
const PROFILE_CACHE_KEY = "control-plane:profile";
const CONNECTIONS_CACHE_KEY = "control-plane:connections";
const EVIDENCE_LIST_CACHE_KEY = "control-plane:evidence-list";
export const AI_STATUS_CACHE_KEY = "control-plane:ai-status";

let warming: Promise<void> | null = null;

export function warmAiStatus(): Promise<void> {
  if (deskCacheFresh(AI_STATUS_CACHE_KEY, CONTROL_PLANE_FRESH_MS)) return Promise.resolve();
  return fetchAiStatus().then((res) => {
    if (res.ok) writeDeskCache(AI_STATUS_CACHE_KEY, res.data);
  });
}

export function warmControlPlane(): Promise<void> {
  if (warming) return warming;
  warming = loadControlPlane().finally(() => {
    warming = null;
  });
  return warming;
}

async function loadControlPlane(): Promise<void> {
  const needKeys = !deskCacheFresh(KEYS_CACHE_KEY, CONTROL_PLANE_FRESH_MS);
  const needUsage = !deskCacheFresh(USAGE_CACHE_KEY, CONTROL_PLANE_FRESH_MS);
  const needProfile = !deskCacheFresh(PROFILE_CACHE_KEY, CONTROL_PLANE_FRESH_MS);
  const needConnections = !deskCacheFresh(CONNECTIONS_CACHE_KEY, CONTROL_PLANE_FRESH_MS);
  const needEvidence = !deskCacheFresh(EVIDENCE_LIST_CACHE_KEY, CONTROL_PLANE_FRESH_MS);
  if (!needKeys && !needUsage && !needProfile && !needConnections && !needEvidence) return;

  const [keysRes, usageRes, profileRes, statusRes, evidenceRes] = await Promise.all([
    needKeys || needConnections ? fetchApiKeys() : Promise.resolve(null),
    needUsage || needConnections ? fetchUsage() : Promise.resolve(null),
    needProfile ? fetchMyProfile() : Promise.resolve(null),
    needConnections ? fetchMcpStatus() : Promise.resolve(null),
    needEvidence ? fetchEvidenceList() : Promise.resolve(null),
  ]);

  if (keysRes?.ok) writeDeskCache(KEYS_CACHE_KEY, keysRes.data);
  if (usageRes?.ok) writeDeskCache(USAGE_CACHE_KEY, usageRes.data);
  if (profileRes?.ok) writeDeskCache(PROFILE_CACHE_KEY, profileRes.data);
  if (evidenceRes?.ok) writeDeskCache(EVIDENCE_LIST_CACHE_KEY, evidenceRes.data.records);

  if (needConnections && (statusRes || keysRes || usageRes)) {
    const keys = keysRes?.ok ? keysRes.data.keys : [];
    const payload = {
      mcpStatus: statusRes?.ok ? statusRes.data : null,
      usage: usageRes?.ok ? usageRes.data : null,
      keys,
      activeKeyCount: keysRes?.ok ? keysRes.data.active_count : null,
    };
    if (statusRes?.ok || keysRes?.ok || usageRes?.ok) {
      writeDeskCache(CONNECTIONS_CACHE_KEY, payload);
    }
  }
}
