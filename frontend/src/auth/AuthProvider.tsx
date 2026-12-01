import { createContext, useContext, useEffect, useState, type ReactNode } from "react"

import { currentClaims, onAuthChange, refresh, type Claims } from "@/lib/auth"

type AuthState = { status: "loading" | "signed-in" | "signed-out"; claims: Claims | null }

const AuthContext = createContext<AuthState>({ status: "loading", claims: null })

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>(() => {
    const c = currentClaims()
    return c ? { status: "signed-in", claims: c } : { status: "loading", claims: null }
  })

  useEffect(() => {
    const off = onAuthChange((claims) =>
      setState(claims ? { status: "signed-in", claims } : { status: "signed-out", claims: null }),
    )
    // Restore a previous session (refresh token) once on load.
    if (!currentClaims()) {
      refresh().then((s) => {
        if (!s) setState({ status: "signed-out", claims: null })
      })
    }
    return off
  }, [])

  return <AuthContext.Provider value={state}>{children}</AuthContext.Provider>
}

export const useAuth = () => useContext(AuthContext)

export function isAdmin(claims: Claims | null): boolean {
  return Boolean(claims?.["cognito:groups"]?.includes("admin"))
}
