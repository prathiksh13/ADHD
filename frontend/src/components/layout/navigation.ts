import { LayoutDashboard, History, UploadCloud, BrainCircuit, ListChecks, TrendingUp, ShieldCheck, MessagesSquare, Settings, type LucideIcon } from "lucide-react";

export interface NavItem {
  label: string;
  href: string;
  icon: LucideIcon;
}

export interface NavSection {
  title: string;
  items: NavItem[];
}

export const navigationSections: NavSection[] = [
  {
    title: "Workspace",
    items: [
      { label: "Overview", href: "/participant", icon: LayoutDashboard },
      { label: "Upload EEG", href: "/participant/upload", icon: UploadCloud },
      { label: "Attune AI", href: "/participant/ai-buddy", icon: MessagesSquare },
      { label: "Session History", href: "/participant/sessions", icon: History },
    ],
  },
  {
    title: "Cognitive Assessment",
    items: [
      { label: "Cognitive Activities", href: "/participant/activities", icon: BrainCircuit },
      { label: "Activity History", href: "/participant/activities/history", icon: ListChecks },
      { label: "Progress", href: "/participant/progress", icon: TrendingUp },
    ],
  },
  {
    title: "Preferences",
    items: [
      { label: "Data & Privacy", href: "/participant/data", icon: ShieldCheck },
      { label: "Settings", href: "/participant/settings", icon: Settings },
    ],
  },
];

export const userNavigation: NavItem[] = navigationSections.flatMap((section) => section.items);

export function getPageTitle(pathname: string) {
  return [...userNavigation].reverse().find((item) => pathname === item.href || (item.href !== "/participant" && pathname.startsWith(item.href + "/")))?.label ?? "My workspace";
}
