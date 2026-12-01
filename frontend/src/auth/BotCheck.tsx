import { forwardRef, useImperativeHandle, useRef } from "react"
import { useTheme } from "next-themes"
import { Turnstile, type TurnstileInstance } from "@marsidev/react-turnstile"

import { config } from "@/lib/config"

export type BotCheckHandle = { reset: () => void }

/**
 * Cloudflare Turnstile widget. Tokens are single-use: the form calls reset() after every
 * submit attempt so a retry gets a fresh token. Verification happens server-side in the
 * Cognito trigger, never in the browser.
 */
export const BotCheck = forwardRef<BotCheckHandle, { onToken: (token: string | null) => void }>(
  function BotCheck({ onToken }, ref) {
    const widget = useRef<TurnstileInstance>(null)
    const { resolvedTheme } = useTheme()
    useImperativeHandle(ref, () => ({
      reset: () => {
        onToken(null)
        widget.current?.reset()
      },
    }))
    return (
      <Turnstile
        ref={widget}
        siteKey={config.turnstileSiteKey}
        onSuccess={onToken}
        onExpire={() => onToken(null)}
        onError={() => onToken(null)}
        options={{ size: "flexible", theme: resolvedTheme === "dark" ? "dark" : "light" }}
      />
    )
  },
)
