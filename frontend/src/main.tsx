import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { ThemeProvider } from "next-themes"
import { BrowserRouter, Navigate, Route, Routes } from "react-router"

import "./index.css"
import { AppLayout, RequireAuth } from "@/app/AppLayout"
import { FormCheckPage } from "@/app/form/FormCheckPage"
import { FormReportPage } from "@/app/form/FormReportPage"
import { HistoryPage } from "@/app/HistoryPage"
import { ProgressPage } from "@/app/ProgressPage"
import { StatusPage } from "@/app/StatusPage"
import { ProfilePage } from "@/app/ProfilePage"
import { TodayPage } from "@/app/TodayPage"
import { SummaryPage } from "@/app/workout/SummaryPage"
import { WorkoutPage } from "@/app/workout/WorkoutPage"
import { AuthProvider } from "@/auth/AuthProvider"
import { CallbackPage } from "@/auth/CallbackPage"
import { ConfirmPage } from "@/auth/ConfirmPage"
import { ForgotPasswordPage } from "@/auth/ForgotPasswordPage"
import { SignInPage } from "@/auth/SignInPage"
import { SignUpPage } from "@/auth/SignUpPage"
import { Toaster } from "@/components/ui/sonner"
import { TooltipProvider } from "@/components/ui/tooltip"
import { ApiError } from "@/lib/api"

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      // Retry transient failures (network, 5xx) with backoff; never retry client errors.
      retry: (count, err) => count < 3 && !(err instanceof ApiError && err.status >= 400 && err.status < 500),
      retryDelay: (attempt) => Math.min(500 * 2 ** attempt, 4000),
    },
  },
})

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <TooltipProvider>
          <BrowserRouter>
            <Routes>
              <Route path="/sign-in" element={<SignInPage />} />
              <Route path="/sign-up" element={<SignUpPage />} />
              <Route path="/confirm" element={<ConfirmPage />} />
              <Route path="/forgot-password" element={<ForgotPasswordPage />} />
              <Route path="/auth/callback" element={<CallbackPage />} />
              <Route element={<RequireAuth />}>
                <Route element={<AppLayout />}>
                  <Route index element={<TodayPage />} />
                  <Route path="/workouts/:workoutId" element={<WorkoutPage />} />
                  <Route path="/workouts/:workoutId/summary" element={<SummaryPage />} />
                  <Route path="/form/report/:analysisId" element={<FormReportPage />} />
                  <Route path="/form/:exercise" element={<FormCheckPage />} />
                  <Route path="/history" element={<HistoryPage />} />
                  <Route path="/progress" element={<ProgressPage />} />
                  <Route path="/profile" element={<ProfilePage />} />
                  <Route path="/status" element={<StatusPage />} />
                </Route>
              </Route>
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </BrowserRouter>
          <Toaster position="top-center" />
        </TooltipProvider>
      </AuthProvider>
    </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
)
