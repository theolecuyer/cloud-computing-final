import { useRef, useState, type FormEvent } from "react"
import { Link, useLocation, useNavigate } from "react-router"

import { AuthLayout, GoogleIcon } from "@/auth/AuthLayout"
import { BotCheck, type BotCheckHandle } from "@/auth/BotCheck"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field, FieldGroup, FieldLabel, FieldSeparator } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { authErrorMessage, signIn, startGoogleSignIn } from "@/lib/auth"

export function SignInPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const returnTo = (location.state as { from?: string } | null)?.from ?? "/"
  const [email, setEmail] = useState((location.state as { email?: string } | null)?.email ?? "")
  const [password, setPassword] = useState("")
  const [token, setToken] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const botCheck = useRef<BotCheckHandle>(null)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!token) return
    setBusy(true)
    setError(null)
    try {
      await signIn(email.trim(), password, token)
      navigate(returnTo, { replace: true })
    } catch (err) {
      if ((err as { name?: string }).name === "UserNotConfirmedException") {
        navigate("/confirm", { state: { email: email.trim() } })
        return
      }
      setError(authErrorMessage(err))
      botCheck.current?.reset()
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title="Sign in"
      description="Log sets by voice, check your form, and let your program adapt."
      footer={
        <>
          New here?{" "}
          <Link to="/sign-up" className="font-medium text-foreground underline underline-offset-4">
            Create an account
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit}>
        <FieldGroup>
          <Field>
            <Button type="button" variant="outline" className="w-full" onClick={() => startGoogleSignIn(returnTo)}>
              <GoogleIcon />
              Continue with Google
            </Button>
          </Field>
          <FieldSeparator>or with email</FieldSeparator>
          {error && (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
          <Field>
            <FieldLabel htmlFor="email">Email</FieldLabel>
            <Input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Field>
            <div className="flex items-center">
              <FieldLabel htmlFor="password">Password</FieldLabel>
              <Link to="/forgot-password" state={{ email }} className="ml-auto text-sm text-muted-foreground underline-offset-4 hover:underline">
                Forgot password?
              </Link>
            </div>
            <Input id="password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </Field>
          <BotCheck ref={botCheck} onToken={setToken} />
          <Field>
            <Button type="submit" className="w-full" disabled={busy || !token}>
              {busy && <Spinner />}
              {token ? "Sign in" : "Verifying you're human…"}
            </Button>
          </Field>
        </FieldGroup>
      </form>
    </AuthLayout>
  )
}
