/**
 * Cognito auth without Amplify: the plain AWS SDK v3 for email/password flows and the
 * Cognito OAuth2 endpoints (Authorization Code + PKCE) for Google.
 *
 * Token handling: ID/access tokens live in memory only; the refresh token is kept in
 * localStorage so a gym-goer stays signed in between visits (trade-off vs. sessionStorage,
 * mitigated by a strict CSP and short-lived access tokens).
 */
import {
  CognitoIdentityProviderClient,
  ConfirmForgotPasswordCommand,
  ConfirmSignUpCommand,
  ForgotPasswordCommand,
  InitiateAuthCommand,
  ResendConfirmationCodeCommand,
  RevokeTokenCommand,
  SignUpCommand,
} from "@aws-sdk/client-cognito-identity-provider"

import { config, redirectUri } from "@/lib/config"

const cognito = new CognitoIdentityProviderClient({ region: config.cognito.region })
const clientId = config.cognito.clientId

const REFRESH_KEY = "fc.refresh"
const PKCE_KEY = "fc.pkce"

export type Claims = {
  sub: string
  email: string
  name?: string
  "cognito:groups"?: string[]
  identities?: { providerName: string }[]
  exp: number
}

type Session = { idToken: string; accessToken: string; expiresAt: number; claims: Claims }

let session: Session | null = null
let refreshing: Promise<Session | null> | null = null
const listeners = new Set<(c: Claims | null) => void>()

function decode(jwt: string): Claims {
  const payload = jwt.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")
  return JSON.parse(decodeURIComponent(escape(atob(payload))))
}

function setSession(idToken: string, accessToken: string, refreshToken?: string) {
  const claims = decode(idToken)
  session = { idToken, accessToken, expiresAt: claims.exp * 1000, claims }
  if (refreshToken) {
    try {
      localStorage.setItem(REFRESH_KEY, refreshToken)
    } catch {
      /* private mode: session-only sign-in */
    }
  }
  listeners.forEach((l) => l(claims))
}

function clearSession() {
  session = null
  try {
    localStorage.removeItem(REFRESH_KEY)
  } catch {
    /* ignore */
  }
  listeners.forEach((l) => l(null))
}

export function onAuthChange(listener: (c: Claims | null) => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function currentClaims(): Claims | null {
  return session?.claims ?? null
}

function storedRefreshToken(): string | null {
  try {
    return localStorage.getItem(REFRESH_KEY)
  } catch {
    return null
  }
}

/** Valid ID token for API calls; refreshes transparently when < 60 s from expiry. */
export async function getIdToken(): Promise<string | null> {
  if (session && session.expiresAt - Date.now() > 60_000) return session.idToken
  const s = await refresh()
  return s?.idToken ?? null
}

/** Restore a session on page load from the stored refresh token. */
export async function refresh(): Promise<Session | null> {
  const token = storedRefreshToken()
  if (!token) return null
  refreshing ??= (async () => {
    try {
      const out = await cognito.send(
        new InitiateAuthCommand({
          ClientId: clientId,
          AuthFlow: "REFRESH_TOKEN_AUTH",
          AuthParameters: { REFRESH_TOKEN: token },
        }),
      )
      const r = out.AuthenticationResult
      if (!r?.IdToken || !r.AccessToken) throw new Error("no tokens")
      setSession(r.IdToken, r.AccessToken, r.RefreshToken)
      return session
    } catch {
      clearSession()
      return null
    } finally {
      refreshing = null
    }
  })()
  return refreshing
}

// ---------------------------------------------------------------- email / password

/** Turnstile token travels in ClientMetadata → verified server-side by the Cognito trigger. */
export async function signUp(email: string, password: string, name: string, turnstileToken: string) {
  await cognito.send(
    new SignUpCommand({
      ClientId: clientId,
      Username: email,
      Password: password,
      UserAttributes: [
        { Name: "email", Value: email },
        ...(name ? [{ Name: "name", Value: name }] : []),
      ],
      ClientMetadata: { turnstileToken },
    }),
  )
}

export async function confirmSignUp(email: string, code: string) {
  await cognito.send(new ConfirmSignUpCommand({ ClientId: clientId, Username: email, ConfirmationCode: code }))
}

export async function resendCode(email: string) {
  await cognito.send(new ResendConfirmationCodeCommand({ ClientId: clientId, Username: email }))
}

export async function signIn(email: string, password: string, turnstileToken: string) {
  const out = await cognito.send(
    new InitiateAuthCommand({
      ClientId: clientId,
      AuthFlow: "USER_PASSWORD_AUTH",
      AuthParameters: { USERNAME: email, PASSWORD: password },
      ClientMetadata: { turnstileToken },
    }),
  )
  const r = out.AuthenticationResult
  if (!r?.IdToken || !r.AccessToken) throw new Error("Sign-in needs an extra step this app doesn't support.")
  setSession(r.IdToken, r.AccessToken, r.RefreshToken)
}

export async function forgotPassword(email: string) {
  await cognito.send(new ForgotPasswordCommand({ ClientId: clientId, Username: email }))
}

export async function confirmForgotPassword(email: string, code: string, password: string) {
  await cognito.send(
    new ConfirmForgotPasswordCommand({ ClientId: clientId, Username: email, ConfirmationCode: code, Password: password }),
  )
}

export async function signOut() {
  const token = storedRefreshToken()
  clearSession()
  if (token) {
    // Revoke server-side so a stolen refresh token stops working too.
    await cognito.send(new RevokeTokenCommand({ ClientId: clientId, Token: token })).catch(() => undefined)
  }
}

// ---------------------------------------------------------------- Google (OAuth 2.0 code + PKCE)

function base64url(bytes: ArrayBuffer | Uint8Array): string {
  const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes)
  return btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "")
}

export async function startGoogleSignIn(returnTo = "/") {
  const verifier = base64url(crypto.getRandomValues(new Uint8Array(48)))
  const state = base64url(crypto.getRandomValues(new Uint8Array(16)))
  const challenge = base64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)))
  sessionStorage.setItem(PKCE_KEY, JSON.stringify({ verifier, state, returnTo }))

  const url = new URL(`${config.cognito.domain}/oauth2/authorize`)
  url.search = new URLSearchParams({
    identity_provider: "Google",
    response_type: "code",
    client_id: clientId,
    redirect_uri: redirectUri(),
    scope: "openid email profile",
    state,
    code_challenge: challenge,
    code_challenge_method: "S256",
  }).toString()
  window.location.assign(url.toString())
}

/** Called on /auth/callback. Returns the path to continue to. */
export async function completeGoogleSignIn(params: URLSearchParams): Promise<string> {
  const saved = JSON.parse(sessionStorage.getItem(PKCE_KEY) ?? "null") as
    | { verifier: string; state: string; returnTo: string }
    | null
  sessionStorage.removeItem(PKCE_KEY)

  const error = params.get("error_description") || params.get("error")
  if (error) throw new Error(error)
  if (!saved || params.get("state") !== saved.state) throw new Error("Sign-in expired or was tampered with. Please try again.")
  const code = params.get("code")
  if (!code) throw new Error("Missing authorization code.")

  const res = await fetch(`${config.cognito.domain}/oauth2/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      client_id: clientId,
      code,
      redirect_uri: redirectUri(),
      code_verifier: saved.verifier,
    }),
  })
  if (!res.ok) throw new Error("Could not complete Google sign-in.")
  const t = (await res.json()) as { id_token: string; access_token: string; refresh_token: string }
  setSession(t.id_token, t.access_token, t.refresh_token)
  return saved.returnTo || "/"
}

/** Human-readable message for Cognito SDK errors. */
export function authErrorMessage(e: unknown): string {
  const err = e as { name?: string; message?: string }
  switch (err?.name) {
    case "UserLambdaValidationException": {
      const m = err.message?.match(/failed with error (.*?)\.?$/)
      return m?.[1] ?? "Verification failed. Please try again."
    }
    case "NotAuthorizedException":
      return "Incorrect email or password."
    case "UsernameExistsException":
      return "An account with this email already exists."
    case "UserNotConfirmedException":
      return "Please confirm your email first."
    case "CodeMismatchException":
      return "That code isn't right. Check your email and try again."
    case "ExpiredCodeException":
      return "That code has expired. Request a new one."
    case "InvalidPasswordException":
      return "Password needs at least 10 characters with upper case, lower case and a number."
    case "LimitExceededException":
    case "TooManyRequestsException":
      return "Too many attempts. Wait a minute and try again."
    default:
      return err?.message || "Something went wrong. Please try again."
  }
}
