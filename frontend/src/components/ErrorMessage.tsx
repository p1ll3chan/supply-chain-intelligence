import { AlertIcon } from './icons'

interface ErrorMessageProps {
  message: string
  onRetry?: () => void
}

export function ErrorMessage({ message, onRetry }: ErrorMessageProps) {
  return (
    <div className="callout callout-danger" role="alert">
      <span className="callout-icon">
        <AlertIcon />
      </span>
      <p className="callout-text">{message}</p>
      {onRetry && (
        <button onClick={onRetry} className="btn btn-secondary btn-sm">
          Retry
        </button>
      )}
    </div>
  )
}
