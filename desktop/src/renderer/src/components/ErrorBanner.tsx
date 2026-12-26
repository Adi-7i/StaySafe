import { Alert, Button } from '@heroui/react'
import { Copy, Check } from 'lucide-react'
import { useState } from 'react'
import { ApiError } from '@/lib/api'
import { formatErrorTitle } from '@/lib/format'

export function ErrorBanner({ error, className }: { error: unknown; className?: string }) {
  const [copied, setCopied] = useState(false)
  if (!error) return null

  const detail =
    error instanceof ApiError
      ? error.detail
      : {
          code: 'error',
          message: error instanceof Error ? error.message : String(error),
          correlation_id: null
        }

  const handleCopy = () => {
    if (!detail.correlation_id) return
    void navigator.clipboard.writeText(detail.correlation_id)
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  return (
    <Alert status="danger" className={className}>
      <Alert.Indicator />
      <Alert.Content>
        <Alert.Title>{formatErrorTitle(detail)}</Alert.Title>
        <Alert.Description className="space-y-1">
          <p>{detail.message}</p>
          {detail.correlation_id && (
            <div className="flex items-center gap-2 pt-0.5 text-xs opacity-80">
              <span>Correlation ID:</span>
              <code className="rounded bg-black/5 px-1.5 py-0.5 font-mono dark:bg-white/10">
                {detail.correlation_id}
              </code>
              <Button
                size="sm"
                variant="ghost"
                isIconOnly
                aria-label="Copy correlation ID"
                onPress={handleCopy}
                className="h-6 w-6 min-w-6"
              >
                {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
              </Button>
            </div>
          )}
        </Alert.Description>
      </Alert.Content>
    </Alert>
  )
}
