import type { ReactNode } from 'react'
import { Modal } from '@heroui/react'

interface DialogFrameProps {
  isOpen: boolean
  onOpenChange: (open: boolean) => void
  title: string
  description?: string
  size?: 'sm' | 'md' | 'lg'
  children: ReactNode
  footer?: ReactNode
}

export function DialogFrame({
  isOpen,
  onOpenChange,
  title,
  description,
  size = 'md',
  children,
  footer
}: DialogFrameProps) {
  return (
    <Modal isOpen={isOpen} onOpenChange={onOpenChange}>
      <Modal.Backdrop variant="blur">
        <Modal.Container size={size} scroll="inside">
          <Modal.Dialog>
            <Modal.CloseTrigger />
            <Modal.Header>
              <Modal.Heading>{title}</Modal.Heading>
              {description && <p className="mt-1 text-xs text-muted">{description}</p>}
            </Modal.Header>
            <Modal.Body className="space-y-4">{children}</Modal.Body>
            {footer && <Modal.Footer className="flex justify-end gap-2">{footer}</Modal.Footer>}
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </Modal>
  )
}

export const fieldInputClass =
  'w-full rounded-lg border border-separator bg-surface px-3 py-2 text-sm text-foreground outline-none transition-colors placeholder:text-muted focus:border-accent focus:ring-2 focus:ring-accent/20 disabled:opacity-60'

export const fieldLabelClass = 'mb-1 block text-xs font-medium text-foreground/80'
