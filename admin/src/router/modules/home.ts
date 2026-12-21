const { VITE_HIDE_HOME } = import.meta.env;
const Layout = () => import("@/layout/index.vue");

export default {
  path: "/",
  name: "Home",
  component: Layout,
  redirect: "/welcome",
  meta: {
    icon: "ep/setting",
    title: "配置管理",
    rank: 0
  },
  children: [
    {
      path: "/welcome",
      name: "Welcome",
      component: () => import("@/views/welcome/index.vue"),
      meta: {
        icon: "ep/document",
        title: "请求记录",
        showLink: VITE_HIDE_HOME === "true" ? false : true
      }
    },
    {
      path: "/rules",
      name: "CloudRules",
      redirect: "/versions",
      meta: { title: "云控规则", showLink: false }
    },
    {
      path: "/presets",
      name: "PresetRules",
      component: () => import("@/views/cloud/presets.vue"),
      meta: {
        title: "预设规则",
        icon: "ep/operation"
      }
    },
    {
      path: "/versions",
      name: "VersionConfigs",
      component: () => import("@/views/cloud/versions.vue"),
      meta: {
        title: "版本配置",
        icon: "ep/collection"
      }
    },
    {
      path: "/certificates",
      name: "Certificates",
      component: () => import("@/views/cloud/certificates.vue"),
      meta: { title: "证书", icon: "ep/key" }
    },
    {
      path: "/settings",
      name: "UpstreamSettings",
      component: () => import("@/views/cloud/settings.vue"),
      meta: { title: "上游设置", icon: "ep/connection" }
    }
  ]
} satisfies RouteConfigsTable;
