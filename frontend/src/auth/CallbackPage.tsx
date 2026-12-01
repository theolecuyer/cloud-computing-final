import { useEffect, useRef, useState } from "react"
import { Link, useNavigate, useSearchParams } from "react-router"

import { AuthLayout } from "@/auth/AuthLayout"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Spinner } from "@/components/ui/spinner"
import { completeGoogleSignIn } from "@/lib/auth"

/** OAuth redirect target: exchanges the Cognito authorization code (PKCE) for tokens. */
export function CallbackPage() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const [error, setError] = useState<string | null>(null)
  const ran = useRef(false) // StrictMode runs effects twice in dev; the code is single-use

  useEffect(() => {
    if (ran.current) return
    ran.current = true
    completeGoogleSignIn(params)
      .then((to) => navigate(to, { replace: true }))
      .catch((e: Error) => setError(e.message))
  }, [params, navigate])

  return (
    <AuthLayout title={error ? "Sign-in failed" : "Signing you in…"}>
      {error ? (
        <div className="flex flex-col gap-4">
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
          <Link to="/sign-in" className="text-sm underline underline-offset-4">
            Back to sign in
          </Link>
        </div>
      ) : (
        <div className="flex justify-center py-6">
          <Spinner className="size-6" />
        </div>
      )}
    </AuthLayout>
  )
}
