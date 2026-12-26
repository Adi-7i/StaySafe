import { useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Chip, Skeleton, Tabs } from '@heroui/react'
import { Plus, Shield } from 'lucide-react'
import { ALL_PERMISSIONS, type Permission, type StaffRole, type StaffUserResponse } from '@shared/types'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { formatDateTime } from '@/lib/format'
import { ErrorBanner } from '@/components/ErrorBanner'
import { RoleChip } from '@/components/StatusChips'
import { DialogFrame, fieldInputClass, fieldLabelClass } from '@/components/DialogFrame'

export function AdminPage() {
  const { hasPermission } = useAuth()
  const queryClient = useQueryClient()

  const canViewStaff = hasPermission('accounts:view')
  const canManageStaff = hasPermission('accounts:manage')
  const canViewAudit = hasPermission('audit:view')

  const [auditAction, setAuditAction] = useState('')
  const [auditTargetType, setAuditTargetType] = useState('')

  const [createOpen, setCreateOpen] = useState(false)
  const [email, setEmail] = useState('')
  const [fullName, setFullName] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<StaffRole>('receptionist')

  const [permTarget, setPermTarget] = useState<StaffUserResponse | null>(null)
  const [permName, setPermName] = useState<Permission>('reports:view')
  const [permEffect, setPermEffect] = useState<'allow' | 'deny'>('allow')

  const staffQuery = useQuery({
    queryKey: ['staff'],
    queryFn: () => api.staff.list({ limit: 100 }),
    enabled: canViewStaff
  })

  const auditQuery = useQuery({
    queryKey: ['audit', auditAction, auditTargetType],
    queryFn: () =>
      api.audit.list({
        action: auditAction.trim() || undefined,
        target_type: auditTargetType.trim() || undefined,
        limit: 50
      }),
    enabled: canViewAudit
  })

  const createMutation = useMutation({
    mutationFn: () =>
      api.staff.create({
        email: email.trim(),
        full_name: fullName.trim(),
        password,
        role
      }),
    onSuccess: () => {
      setCreateOpen(false)
      setEmail('')
      setFullName('')
      setPassword('')
      void queryClient.invalidateQueries({ queryKey: ['staff'] })
    }
  })

  const toggleActiveMutation = useMutation({
    mutationFn: (u: StaffUserResponse) => api.staff.update(u.id, { is_active: !u.is_active }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['staff'] })
  })

  const overrideMutation = useMutation({
    mutationFn: () =>
      api.staff.setPermissionOverride(permTarget!.id, {
        permission: permName,
        effect: permEffect
      }),
    onSuccess: () => {
      setPermTarget(null)
      void queryClient.invalidateQueries({ queryKey: ['staff'] })
    }
  })

  const handleCreate = (e: FormEvent) => {
    e.preventDefault()
    createMutation.mutate()
  }

  return (
    <Tabs>
      <Tabs.ListContainer>
        <Tabs.List aria-label="Admin tabs">
          {canViewStaff && (
            <Tabs.Tab id="staff">
              Staff Accounts
              <Tabs.Indicator />
            </Tabs.Tab>
          )}
          {canViewAudit && (
            <Tabs.Tab id="audit">
              Audit Logs
              <Tabs.Indicator />
            </Tabs.Tab>
          )}
        </Tabs.List>
      </Tabs.ListContainer>

      {canViewStaff && (
        <Tabs.Panel id="staff" className="space-y-4 pt-4">
          {canManageStaff && (
            <div className="flex justify-end">
              <Button size="sm" variant="primary" onPress={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" /> Add Staff Account
              </Button>
            </div>
          )}
          <ErrorBanner error={staffQuery.error || toggleActiveMutation.error} />
          <Card>
            <Card.Content className="overflow-x-auto p-0">
              {staffQuery.isLoading ? (
                <Skeleton className="m-4 h-28 rounded-lg" />
              ) : (
                <table className="w-full text-left text-sm">
                  <thead className="border-b border-separator bg-default/30 text-xs uppercase text-muted">
                    <tr>
                      <th className="px-4 py-3 font-medium">Name</th>
                      <th className="px-4 py-3 font-medium">Email</th>
                      <th className="px-4 py-3 font-medium">Role</th>
                      <th className="px-4 py-3 font-medium">Status</th>
                      <th className="px-4 py-3 font-medium">Last Login</th>
                      {canManageStaff && <th className="px-4 py-3 text-right font-medium">Actions</th>}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-separator">
                    {staffQuery.data?.items.map((u) => (
                      <tr key={u.id}>
                        <td className="px-4 py-3 font-medium">{u.full_name}</td>
                        <td className="px-4 py-3 text-muted">{u.email}</td>
                        <td className="px-4 py-3">
                          <RoleChip role={u.role} />
                        </td>
                        <td className="px-4 py-3">
                          <Chip size="sm" variant="soft" color={u.is_active ? 'success' : 'danger'}>
                            {u.is_active ? 'Active' : 'Disabled'}
                          </Chip>
                        </td>
                        <td className="px-4 py-3 text-xs text-muted tabular-nums">
                          {formatDateTime(u.last_login_at)}
                        </td>
                        {canManageStaff && (
                          <td className="px-4 py-3">
                            <div className="flex justify-end gap-1.5">
                              <Button
                                size="sm"
                                variant="secondary"
                                onPress={() => setPermTarget(u)}
                              >
                                <Shield className="h-3.5 w-3.5" /> Permissions
                              </Button>
                              <Button
                                size="sm"
                                variant={u.is_active ? 'danger-soft' : 'outline'}
                                onPress={() => toggleActiveMutation.mutate(u)}
                              >
                                {u.is_active ? 'Disable' : 'Enable'}
                              </Button>
                            </div>
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card.Content>
          </Card>
        </Tabs.Panel>
      )}

      {canViewAudit && (
        <Tabs.Panel id="audit" className="space-y-4 pt-4">
          <div className="flex flex-wrap gap-3">
            <input
              value={actionOrBlank(auditAction)}
              onChange={(e) => setAuditAction(e.target.value)}
              placeholder="Filter action (e.g. stay.checked_in)"
              className={`${fieldInputClass} max-w-xs`}
            />
            <input
              value={actionOrBlank(auditTargetType)}
              onChange={(e) => setAuditTargetType(e.target.value)}
              placeholder="Filter target type (e.g. booking)"
              className={`${fieldInputClass} max-w-xs`}
            />
          </div>
          <ErrorBanner error={auditQuery.error} />
          <Card>
            <Card.Content className="overflow-x-auto p-0">
              {auditQuery.isLoading ? (
                <Skeleton className="m-4 h-28 rounded-lg" />
              ) : !auditQuery.data?.items.length ? (
                <p className="p-8 text-center text-sm text-muted">No audit logs found.</p>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-separator bg-default/30 uppercase text-muted">
                    <tr>
                      <th className="px-4 py-3 font-medium">Occurred</th>
                      <th className="px-4 py-3 font-medium">Action</th>
                      <th className="px-4 py-3 font-medium">Target</th>
                      <th className="px-4 py-3 font-medium">Correlation ID</th>
                      <th className="px-4 py-3 font-medium">Changes</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-separator">
                    {auditQuery.data.items.map((log) => (
                      <tr key={log.id} className="align-top">
                        <td className="whitespace-nowrap px-4 py-2.5 text-muted tabular-nums">
                          {formatDateTime(log.occurred_at)}
                        </td>
                        <td className="px-4 py-2.5 font-mono font-semibold">{log.action}</td>
                        <td className="px-4 py-2.5">
                          <span className="text-muted">{log.target_type}:</span>{' '}
                          <span className="font-mono">{log.target_id.slice(0, 8)}</span>
                        </td>
                        <td className="px-4 py-2.5 font-mono text-muted">
                          {log.correlation_id ? log.correlation_id.slice(0, 12) : '—'}
                        </td>
                        <td className="max-w-sm truncate px-4 py-2.5 font-mono text-muted">
                          {log.new_values ? JSON.stringify(log.new_values) : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card.Content>
          </Card>
        </Tabs.Panel>
      )}

      {/* Create Staff Modal */}
      <DialogFrame
        isOpen={createOpen}
        onOpenChange={setCreateOpen}
        title="Create Staff Account"
        size="sm"
        footer={
          <>
            <Button variant="ghost" onPress={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              type="submit"
              form="staff-create-form"
              isDisabled={createMutation.isPending}
            >
              Create Account
            </Button>
          </>
        }
      >
        <ErrorBanner error={createMutation.error} />
        <form id="staff-create-form" onSubmit={handleCreate} className="space-y-3">
          <div>
            <label className={fieldLabelClass}>Full Name *</label>
            <input
              required
              minLength={2}
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className={fieldInputClass}
            />
          </div>
          <div>
            <label className={fieldLabelClass}>Email *</label>
            <input
              required
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className={fieldInputClass}
            />
          </div>
          <div>
            <label className={fieldLabelClass}>Temporary Password (min 10 chars) *</label>
            <input
              required
              minLength={10}
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={fieldInputClass}
            />
          </div>
          <div>
            <label className={fieldLabelClass}>Role</label>
            <select
              value={role}
              onChange={(e) => setRole(e.target.value as StaffRole)}
              className={fieldInputClass}
            >
              <option value="receptionist">Receptionist</option>
              <option value="manager">Manager</option>
              <option value="admin">Admin</option>
            </select>
          </div>
        </form>
      </DialogFrame>

      {/* Permission Override Modal */}
      <DialogFrame
        isOpen={Boolean(permTarget)}
        onOpenChange={(open) => !open && setPermTarget(null)}
        title={`Permission Override — ${permTarget?.full_name ?? ''}`}
        description="Per-user allow/deny overrides layer on top of the built-in role permissions."
        size="sm"
        footer={
          <>
            <Button variant="ghost" onPress={() => setPermTarget(null)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              isDisabled={overrideMutation.isPending}
              onPress={() => overrideMutation.mutate()}
            >
              Apply Override
            </Button>
          </>
        }
      >
        <ErrorBanner error={overrideMutation.error} />
        <div>
          <label className={fieldLabelClass}>Permission</label>
          <select
            value={permName}
            onChange={(e) => setPermName(e.target.value as Permission)}
            className={fieldInputClass}
          >
            {ALL_PERMISSIONS.map((p) => (
              <option key={p} value={p}>
                {p}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className={fieldLabelClass}>Effect</label>
          <select
            value={permEffect}
            onChange={(e) => setPermEffect(e.target.value as 'allow' | 'deny')}
            className={fieldInputClass}
          >
            <option value="allow">Allow</option>
            <option value="deny">Deny</option>
          </select>
        </div>
      </DialogFrame>
    </Tabs>
  )
}

function actionOrBlank(val: string): string {
  return val
}
