import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button, Card, Chip, Separator, Spinner } from '@heroui/react'
import { Moon, Server, ShieldCheck, Sun } from 'lucide-react'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { useAppTheme } from '@/lib/theme'
import { ErrorBanner } from '@/components/ErrorBanner'
import { fieldInputClass, fieldLabelClass } from '@/components/DialogFrame'

export function LoginPage() {
  const { login, enterPreviewMode, apiBaseUrl, setApiBaseUrl, encryptionAvailable } = useAuth()
  const { resolvedTheme, toggleTheme } = useAppTheme()
  const navigate = useNavigate()

  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<unknown>(null)

  const [showServer, setShowServer] = useState(false)
  const [serverDraft, setServerDraft] = useState(apiBaseUrl)
  const [serverStatus, setServerStatus] = useState<{
    kind: 'idle' | 'checking' | 'ok' | 'degraded' | 'error'
    message: string
  }>({ kind: 'idle', message: '' })

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setError(null)
    setSubmitting(true)
    try {
      await login(email.trim(), password)
      navigate('/', { replace: true })
    } catch (err) {
      setError(err)
    } finally {
      setSubmitting(false)
    }
  }

  const handleSaveAndTestServer = async () => {
    setServerStatus({ kind: 'checking', message: 'Testing connection...' })
    const saved = await setApiBaseUrl(serverDraft)
    if (!saved.ok) {
      setServerStatus({ kind: 'error', message: saved.error || 'Invalid URL.' })
      return
    }
    try {
      await api.health.live()
      try {
        const ready = await api.health.ready()
        setServerStatus({
          kind: ready.status === 'ok' ? 'ok' : 'degraded',
          message: ready.status === 'ok' ? 'API live & database ready.' : `API live (${ready.detail})`
        })
      } catch {
        setServerStatus({
          kind: 'degraded',
          message: 'API is live, but database readiness returned 503 (unconfigured or offline).'
        })
      }
    } catch {
      setServerStatus({ kind: 'error', message: 'Could not reach /api/v1/health/live at that URL.' })
    }
  }

  return (
    <div className="relative flex min-h-screen w-screen items-center justify-center bg-background p-6 text-foreground">
      <div className="absolute right-5 top-5">
        <Button
          size="sm"
          variant="ghost"
          isIconOnly
          aria-label="Toggle theme"
          onPress={toggleTheme}
        >
          {resolvedTheme === 'light' ? <Moon className="h-4 w-4" /> : <Sun className="h-4 w-4" />}
        </Button>
      </div>

      <div className="grid w-full max-w-4xl grid-cols-1 overflow-hidden rounded-2xl border border-separator bg-surface shadow-lg md:grid-cols-12">
        {/* Brand Panel */}
        <div className="flex flex-col justify-between bg-accent p-8 text-accent-foreground md:col-span-5">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/20 text-sm font-bold">
              SE
            </div>
            <div>
              <div className="text-lg font-semibold leading-tight">StayEasy</div>
              <div className="text-xs opacity-80">Cynerza Systems</div>
            </div>
          </div>

          <div className="my-10 space-y-3">
            <h2 className="text-2xl font-semibold leading-snug tracking-tight">
              Calm, precise front-desk operations.
            </h2>
            <p className="text-sm opacity-85">
              Single-hotel reservations, walk-ins, live room board, immutable payment ledger, and
              audit trail connected directly to your StayEasy backend.
            </p>
          </div>

          <div className="flex items-center gap-2 text-xs opacity-85">
            <ShieldCheck className="h-4 w-4 shrink-0" />
            <span>
              {encryptionAvailable
                ? 'Sessions encrypted via OS safeStorage'
                : 'Sessions kept in memory only (OS encryption unavailable)'}
            </span>
          </div>
        </div>

        {/* Sign-In Form */}
        <div className="p-8 md:col-span-7">
          <Card variant="transparent" className="border-none p-0 shadow-none">
            <Card.Header className="px-0 pt-0">
              <Card.Title className="text-xl">Staff Sign In</Card.Title>
              <Card.Description>
                Authenticate with your StayEasy staff email and password.
              </Card.Description>
            </Card.Header>

            <Card.Content className="space-y-5 px-0 pb-0">
              <ErrorBanner error={error} />

              <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
                <div>
                  <label htmlFor="login-email" className={fieldLabelClass}>
                    Email address
                  </label>
                  <input
                    id="login-email"
                    type="email"
                    required
                    autoComplete="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="admin@hotel.local"
                    className={fieldInputClass}
                  />
                </div>

                <div>
                  <label htmlFor="login-password" className={fieldLabelClass}>
                    Password
                  </label>
                  <input
                    id="login-password"
                    type="password"
                    required
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Enter your password"
                    className={fieldInputClass}
                  />
                </div>

                <Button type="submit" variant="primary" className="w-full" isDisabled={submitting}>
                  {submitting ? <Spinner size="sm" /> : 'Sign in to StayEasy'}
                </Button>
              </form>

              {import.meta.env.DEV && (
                <Button
                  variant="secondary"
                  className="w-full"
                  onPress={() => {
                    void enterPreviewMode().then(() => navigate('/', { replace: true }))
                  }}
                >
                  Preview UI with sample data (dev only)
                </Button>
              )}

              <Separator />

              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-xs text-muted">
                    <Server className="h-3.5 w-3.5" />
                    <span className="truncate font-mono">{apiBaseUrl}</span>
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    onPress={() => {
                      setServerDraft(apiBaseUrl)
                      setShowServer((s) => !s)
                    }}
                  >
                    {showServer ? 'Hide settings' : 'Server settings'}
                  </Button>
                </div>

                {showServer && (
                  <div className="space-y-2.5 rounded-xl border border-separator bg-default/30 p-3.5">
                    <div>
                      <label htmlFor="server-url" className={fieldLabelClass}>
                        FastAPI Backend Base URL
                      </label>
                      <input
                        id="server-url"
                        type="url"
                        value={serverDraft}
                        onChange={(e) => setServerDraft(e.target.value)}
                        placeholder="http://127.0.0.1:8000"
                        className={fieldInputClass}
                      />
                      <p className="mt-1 text-[11px] text-muted">
                        Use <code>http://127.0.0.1:8000</code> locally or <code>https://</code> for
                        a remote VPS.
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Button
                        size="sm"
                        variant="secondary"
                        isDisabled={serverStatus.kind === 'checking'}
                        onPress={() => void handleSaveAndTestServer()}
                      >
                        {serverStatus.kind === 'checking' ? 'Testing...' : 'Save & Test Connection'}
                      </Button>
                      {serverStatus.kind !== 'idle' && serverStatus.kind !== 'checking' && (
                        <Chip
                          size="sm"
                          variant="soft"
                          color={
                            serverStatus.kind === 'ok'
                              ? 'success'
                              : serverStatus.kind === 'degraded'
                                ? 'warning'
                                : 'danger'
                          }
                        >
                          {serverStatus.kind.toUpperCase()}
                        </Chip>
                      )}
                    </div>
                    {serverStatus.message && (
                      <p className="text-xs text-muted">{serverStatus.message}</p>
                    )}
                  </div>
                )}
              </div>
            </Card.Content>
          </Card>
        </div>
      </div>
    </div>
  )
}
