import { useState, type FormEvent } from "react"
import { Link, useLocation, useNavigate } from "react-router"
import { toast } from "sonner"

import { AuthLayout } from "@/auth/AuthLayout"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { InputOTP, InputOTPGroup, InputOTPSlot } from "@/components/ui/input-otp"
import { Spinner } from "@/components/ui/spinner"
import { authErrorMessage, confirmForgotPassword, forgotPassword } from "@/lib/auth"

export function ForgotPasswordPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState((location.state as { email?: string } | null)?.email ?? "")
  const [stage, setStage] = useState<"request" | "reset">("request")
  const [code, setCode] = useState("")
  const [password, setPassword] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      if (stage === "request") {
        await forgotPassword(email.trim())
        setStage("reset")
      } else {
        await confirmForgotPassword(email.trim(), code, password)
        toast.success("Password updated. Sign in with your new password.")
        navigate("/sign-in", { state: { email: email.trim() } })
      }
    } catch (err) {
      setError(authErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      description={stage === "request" ? "We'll email you a code." : `Enter the code sent to ${email}.`}
      footer={
        <Link to="/sign-in" className="underline underline-offset-4">
          Back to sign in
        </Link>
      }
    >
      <form onSubmit={onSubmit}>
        <FieldGroup>
          {error && (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
          {stage === "request" ? (
            <Field>
              <FieldLabel htmlFor="email">Email</FieldLabel>
              <Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
            </Field>
          ) : (
            <>
              <Field>
                <FieldLabel htmlFor="code">Code</FieldLabel>
                <InputOTP id="code" maxLength={6} value={code} onChange={setCode} autoComplete="one-time-code">
                  <InputOTPGroup>
                    {[0, 1, 2, 3, 4, 5].map((i) => (
                      <InputOTPSlot key={i} index={i} />
                    ))}
                  </InputOTPGroup>
                </InputOTP>
              </Field>
              <Field>
                <FieldLabel htmlFor="password">New password</FieldLabel>
                <Input id="password" type="password" autoComplete="new-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
                <FieldDescription>At least 10 characters, with upper case, lower case and a number.</FieldDescription>
              </Field>
            </>
          )}
          <Field>
            <Button type="submit" className="w-full" disabled={busy || (stage === "reset" && code.length !== 6)}>
              {busy && <Spinner />}
              {stage === "request" ? "Send code" : "Set new password"}
            </Button>
          </Field>
        </FieldGroup>
      </form>
    </AuthLayout>
  )
}
