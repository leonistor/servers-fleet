import { cn } from 'cn';
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
} from '@/components/ui/sidebar';
import { LayoutGrid, ScrollText, Waypoints } from 'lucide-react';
import type { ReactNode } from 'react';
import type { View } from '@/route';

export type NavView = View;

interface NavEntry {
  view: NavView;
  label: string;
  icon: typeof LayoutGrid;
  /** What will live there. Named even when nothing is there yet. */
  hint: string;
  planned: boolean;
}

const NAV: NavEntry[] = [
  {
    view: 'subjects',
    label: 'Subjects',
    icon: LayoutGrid,
    hint: 'every declared subject, beside what was observed of it',
    planned: false,
  },
  {
    view: 'topology',
    label: 'Topology',
    icon: Waypoints,
    hint: "the fleet's graph — what depends on what",
    planned: false,
  },
  {
    view: 'logs',
    label: 'Logs',
    icon: ScrollText,
    hint: "the fleet's event feed — what happened, and when",
    planned: false,
  },
];

/**
 * The frame: a classic sidebar on the left, the view in the middle, and the
 * detail sheet over it on the right.
 *
 * The sidebar is navigation only.
 */
export function AppShell({
  route,
  onNavigate,
  footer,
  children,
}: {
  route: { view: NavView };
  onNavigate: (view: NavView) => void;
  footer?: ReactNode;
  children: ReactNode;
}) {
  const active: NavView = route.view;
  return (
    <SidebarProvider
      className="h-svh overflow-hidden"
      style={{ '--sidebar-width': '11rem' } as React.CSSProperties}
    >
      <Sidebar collapsible="none" className="border-r border-sidebar-border">
        <SidebarHeader className="px-4 pt-4 pb-3">
          <div className="flex flex-col gap-0.5">
            <span className="font-heading text-sm leading-none font-semibold tracking-tight text-sidebar-foreground">
              Fleet
            </span>
            <span className="font-mono text-[10px] tracking-wider text-muted-foreground uppercase">dashboard</span>
          </div>
        </SidebarHeader>
        <SidebarContent>
          <SidebarGroup className="p-2">
            <SidebarGroupLabel className="h-6 px-2 text-[10px] tracking-wider uppercase">Fleet</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {NAV.map((entry) => (
                  <SidebarMenuItem key={entry.view}>
                    <SidebarMenuButton
                      isActive={active === entry.view}
                      onClick={() => onNavigate(entry.view)}
                      title={entry.hint}
                      className={cn(
                        'h-8 text-[13px]',
                        entry.planned && !active && 'text-muted-foreground/70',
                      )}
                    >
                      <entry.icon className="size-4" />
                      <span>{entry.label}</span>
                      {entry.planned && (
                        <SidebarMenuBadge className="ml-auto font-mono text-[9px] tracking-wider uppercase">
                          planned
                        </SidebarMenuBadge>
                      )}
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </SidebarContent>
        {footer && <SidebarFooter className="px-4 pb-4">{footer}</SidebarFooter>}
      </Sidebar>
      <SidebarInset className="min-h-0 min-w-0 overflow-hidden">{children}</SidebarInset>
    </SidebarProvider>
  );
}
