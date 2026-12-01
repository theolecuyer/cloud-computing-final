import { useRef, useState, type FormEvent } from "react"
import { Link, useNavigate } from "react-router"

import { AuthLayout, GoogleIcon } from "@/auth/AuthLayout"
import { BotCheck, type BotCheckHandle } from "@/auth/BotCheck"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldSeparator } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { authErrorMessage, signUp, startGoogleSignIn } from "@/lib/auth"

const PASSWORD_RULE = /^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).{10,}$/

export function SignUpPage() {
  const navigate = useNavigate()
  const [name, setName] = useState("")
  const [email, setEmail] = useState("")
  const [password, setPassword] = useState("")
  const [token, setToken] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const botCheck = useRef<BotCheckHandle>(null)
  const passwordOk = PASSWORD_RULE.test(password)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!token || !passwordOk) return
    setBusy(true)
    setError(null)
    try {
      await signUp(email.trim(), password, name.trim(), token)
      navigate("/confirm", { state: { email: email.trim() } })
    } catch (err) {
      setError(authErrorMessage(err))
      botCheck.current?.reset()
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title="Create your account"
      description="Free. Takes a minute."
      footer={
        <>
          Already have an account?{" "}
          <Link to="/sign-in" className="font-medium text-foreground underline underline-offset-4">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit}>
        <FieldGroup>
          <Field>
            <Button type="button" variant="outline" className="w-full" onClick={() => startGoogleSignIn("/")}>
              <GoogleIcon />
              Sign up with Google
            </Button>
          </Field>
          <FieldSeparator>or with email</FieldSeparator>
          {error && (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
          <Field>
            <FieldLabel htmlFor="name">Name</FieldLabel>
            <Input id="name" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field>
            <FieldLabel htmlFor="email">Email</FieldLabel>
            <Input id="email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Field data-invalid={password.length > 0 && !passwordOk}>
            <FieldLabel htmlFor="password">Password</FieldLabel>
            <Input
              id="password"
              type="password"
              autoComplete="new-password"
              required
              aria-invalid={password.length > 0 && !passwordOk}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <FieldDescription>At least 10 characters, with upper case, lower case and a number.</FieldDescription>
          </Field>
          <BotCheck ref={botCheck} onToken={setToken} />
          <Field>
            <Button type="submit" className="w-full" disabled={busy || !token || !passwordOk}>
              {busy && <Spinner />}
              {token ? "Create account" : "Verifying you're human…"}
            </Button>
          </Field>
        </FieldGroup>
      </form>
    </AuthLayout>
  )
}
