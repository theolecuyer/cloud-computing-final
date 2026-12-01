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
import { authErrorMessage, confirmSignUp, resendCode } from "@/lib/auth"

export function ConfirmPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const [email, setEmail] = useState((location.state as { email?: string } | null)?.email ?? "")
  const [code, setCode] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await confirmSignUp(email.trim(), code)
      toast.success("Email confirmed. Sign in to continue.")
      navigate("/sign-in", { state: { email: email.trim() } })
    } catch (err) {
      setError(authErrorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  async function onResend() {
    try {
      await resendCode(email.trim())
      toast.success("New code sent.")
    } catch (err) {
      setError(authErrorMessage(err))
    }
  }

  return (
    <AuthLayout
      title="Check your email"
      description="Enter the 6-digit code we sent you."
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
          <Field>
            <FieldLabel htmlFor="email">Email</FieldLabel>
            <Input id="email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Field>
            <FieldLabel htmlFor="code">Verification code</FieldLabel>
            <InputOTP id="code" maxLength={6} value={code} onChange={setCode} autoComplete="one-time-code">
              <InputOTPGroup>
                {[0, 1, 2, 3, 4, 5].map((i) => (
                  <InputOTPSlot key={i} index={i} />
                ))}
              </InputOTPGroup>
            </InputOTP>
            <FieldDescription>
              Didn't get it?{" "}
              <button type="button" onClick={onResend} className="underline underline-offset-4">
                Resend code
              </button>
            </FieldDescription>
          </Field>
          <Field>
            <Button type="submit" className="w-full" disabled={busy || code.length !== 6 || !email}>
              {busy && <Spinner />}
              Confirm email
            </Button>
          </Field>
        </FieldGroup>
      </form>
    </AuthLayout>
  )
}
