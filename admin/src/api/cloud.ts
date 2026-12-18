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
  githubPath: string;
  githubTokenSet?: boolean;
};
export type JsonRule = {
  document: Record<string, any>;
  descriptions: Record<string, string>;
  revision: number;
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
  data?: any
): Promise<T> {
  try {
    return await http.request<T>(
      method,
      `/api/${path}`,
      method === "get" ? { params: data } : { data }
    );
  } catch (error: any) {
    ElMessage.error(
      error.response?.data?.detail ?? error.message ?? "请求失败"
    );
    throw error;
  }
}

export async function download(
  path: string,
  filename: string,
  params?: Record<string, any>
) {
  const blob = await http.request<Blob>("get", `/api/${path}`, {
    responseType: "blob",
    params
  });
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
