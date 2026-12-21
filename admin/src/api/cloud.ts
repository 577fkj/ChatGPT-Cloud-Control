import { http } from "@/utils/http";
import { ElMessage } from "element-plus";

export type Parameter = {
  path: string[];
  label: string;
  type: string;
  value: any;
  original: any;
  overridden: boolean;
};
export type Rule = {
  section: string;
  id: string;
  name: string;
  title: string;
  description: string;
  confidence: string;
  candidateNames: string[];
  feature: string;
  featureName: string;
  source: any[];
  version: number;
  ruleId: string;
  value: any;
  original: any;
  overridden: boolean;
  parameters: Parameter[];
};
export type Network = {
  proxy: string;
  upstreamIp: string;
  githubRepo: string;
  githubBranch: string;
  matchPatch: boolean;
  processWebRequests: boolean;
  githubTokenSet?: boolean;
};
export type JsonRule = {
  document: Record<string, any>;
  descriptions: Record<string, string>;
  revision: number;
};
export type PresetGroupItem = {
  feature: string;
  name: string;
  section: string;
  id: string;
  value: any;
  enabled: boolean;
  versions: {
    version: string;
    section: string;
    id: string;
    hasRule: boolean;
    hasDefault: boolean;
    defaultValue: any;
  }[];
};
export type PresetGroup = {
  id: string;
  name: string;
  enabled: boolean;
  source: "cloud" | "local";
  items: PresetGroupItem[];
};
export type PresetSummary = {
  cloud: PresetGroup[];
  local: PresetGroup[];
};
export type ReviewItem = {
  section: string;
  id: string;
  name: string;
  title: string;
  kind: "added" | "removed" | "changed";
  localExists: boolean;
  cloudExists: boolean;
  localDocument: any;
  cloudDocument: any;
  descriptions: Record<string, string>;
  changes: {
    path: string[];
    localExists: boolean;
    cloudExists: boolean;
    local: any;
    cloud: any;
  }[];
};
export type ReplayReview = {
  id: string;
  requestId: number;
  fetchedAt: number;
  revision: number;
  profileName?: string;
  clientVersion?: string;
  localTime?: number;
  cloudTime?: number;
  requiresFullChoice: boolean;
  summary: { added: number; removed: number; changed: number };
  items: ReviewItem[];
};

export async function api<T = any>(
  method: "get" | "post" | "put" | "delete",
  path: string,
  data?: any,
  options: { silent?: boolean } = {}
): Promise<T> {
  try {
    return await http.request<T>(
      method,
      `/api/${path}`,
      method === "get" ? { params: data } : { data }
    );
  } catch (error: any) {
    if (!options.silent) {
      const detail = error.response?.data?.detail;
      ElMessage.error(
        typeof detail === "string"
          ? detail
          : (detail?.message ?? error.message ?? "请求失败")
      );
    }
    throw error;
  }
}

export async function download(
  path: string,
  filename: string,
  params?: Record<string, any>
) {
  let blob: Blob;
  try {
    blob = await http.request<Blob>(
      "get",
      path.startsWith("/") ? path : `/api/${path}`,
      {
        responseType: "blob",
        params
      }
    );
  } catch (error: any) {
    let message = error.message ?? "下载失败";
    if (error.response?.data instanceof Blob) {
      try {
        const detail = JSON.parse(await error.response.data.text()).detail;
        message =
          typeof detail === "string" ? detail : (detail?.message ?? message);
      } catch {}
    }
    ElMessage.error(message);
    throw error;
  }
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function date(value: number | string) {
  return value
    ? new Date(
        typeof value === "number" ? value * 1000 : value
      ).toLocaleString()
    : "—";
}
