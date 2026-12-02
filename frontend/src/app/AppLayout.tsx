import { Activity, CalendarDays, ChartLine, Dumbbell, History, LogOut, UserRound } from "lucide-react"
import { NavLink, Navigate, Outlet, useLocation, useNavigate } from "react-router"

import { useAuth } from "@/auth/AuthProvider"
import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
} from "@/components/ui/sidebar"
import { Spinner } from "@/components/ui/spinner"
import { cn } from "@/lib/utils"
import { signOut } from "@/lib/auth"

const NAV = [
  { to: "/", label: "Today", icon: CalendarDays, end: true },
  { to: "/history", label: "History", icon: History },
  { to: "/progress", label: "Progress", icon: ChartLine },
  { to: "/profile", label: "Profile", icon: UserRound },
]

/** Gate for signed-in routes. */
export function RequireAuth() {
  const { status } = useAuth()
  const location = useLocation()
  if (status === "loading") {
    return (
      <div className="flex min-h-svh items-center justify-center">
        <Spinner className="size-6" />
      </div>
    )
  }
  if (status === "signed-out") return <Navigate to="/sign-in" replace state={{ from: location.pathname }} />
  return <Outlet />
}

export function AppLayout() {
  const { claims } = useAuth()
  const navigate = useNavigate()
  const initials = (claims?.name || claims?.email || "?").slice(0, 1).toUpperCase()

  async function onSignOut() {
    await signOut()
    navigate("/sign-in", { replace: true })
  }

  return (
    <SidebarProvider>
      {/* Desktop: sidebar. Mobile: bottom tab bar (thumb-reachable at the gym). */}
      <Sidebar collapsible="none" className="hidden h-svh border-r md:flex">
        <SidebarHeader>
          <div className="flex items-center gap-2 px-2 py-1.5 font-medium">
            <div className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <Dumbbell className="size-4" />
            </div>
            FormCoach
          </div>
        </SidebarHeader>
        <SidebarContent>
          <SidebarGroup>
            <SidebarGroupContent>
              <SidebarMenu>
                {NAV.map((item) => (
                  <SidebarMenuItem key={item.to}>
                    <NavLink to={item.to} end={item.end}>
                      {({ isActive }) => (
                        <SidebarMenuButton isActive={isActive}>
                          <item.icon />
                          <span>{item.label}</span>
                        </SidebarMenuButton>
                      )}
                    </NavLink>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </SidebarContent>
        <SidebarFooter>
          <SidebarMenu>
            <SidebarMenuItem>
              <NavLink to="/status">
                {({ isActive }) => (
                  <SidebarMenuButton isActive={isActive}>
                    <Activity />
                    <span>System status</span>
                  </SidebarMenuButton>
                )}
              </NavLink>
            </SidebarMenuItem>
            <SidebarMenuItem>
              <div className="flex items-center gap-2 px-2 py-1.5">
                <Avatar className="size-7">
                  <AvatarFallback className="text-xs">{initials}</AvatarFallback>
                </Avatar>
                <div className="min-w-0 flex-1 truncate text-sm">{claims?.email}</div>
              </div>
            </SidebarMenuItem>
            <SidebarMenuItem>
              <SidebarMenuButton onClick={onSignOut}>
                <LogOut />
                <span>Sign out</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarFooter>
      </Sidebar>

      <SidebarInset className="min-h-svh">
        <main className="mx-auto w-full max-w-2xl flex-1 px-4 pt-6 pb-28 md:px-8 md:pb-10">
          <Outlet />
        </main>
      </SidebarInset>

      <nav className="fixed inset-x-0 bottom-0 z-40 border-t bg-background/95 pb-[env(safe-area-inset-bottom)] backdrop-blur md:hidden">
        <ul className="mx-auto grid max-w-md grid-cols-4">
          {NAV.map((item) => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    "flex flex-col items-center gap-1 py-2.5 text-[11px] font-medium text-muted-foreground",
                    isActive && "text-foreground",
                  )
                }
              >
                <item.icon className="size-5" />
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </SidebarProvider>
  )
}
