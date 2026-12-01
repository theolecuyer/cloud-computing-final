function required(name: keyof ImportMetaEnv): string {
  const value = import.meta.env[name]
  if (!value) throw new Error(`Missing ${name} in .env`)
  return value as string
}

export const config = {
  apiUrl: required("VITE_API_URL"),
  cognito: {
    region: required("VITE_COGNITO_REGION"),
    clientId: required("VITE_COGNITO_CLIENT_ID"),
    domain: required("VITE_COGNITO_DOMAIN"),
  },
  turnstileSiteKey: required("VITE_TURNSTILE_SITE_KEY"),
} as const

export const redirectUri = () => `${window.location.origin}/auth/callback`
