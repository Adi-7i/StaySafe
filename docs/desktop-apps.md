# StayEasy Desktop Clients

StayEasy includes **two isolated desktop client implementations** that consume the existing FastAPI backend (`/api/v1`) without modifying `src/stayeasy/`.

| Directory | Stack | Status |
| --- | --- | --- |
| `desktop/` | Electron 35, React 19, TypeScript, Tailwind CSS v4, HeroUI v3 (`3.2.9`), TanStack Query, Vitest | Built, typechecked, and unit-tested (`12/12` passing) |
| `desktop-win/` | C# native **WinUI 3** (unpackaged), `.NET 10`, `CommunityToolkit.Mvvm`, Windows DPAPI, xUnit | Scaffolded; NuGet restore/build pending in a shell trusting `api.nuget.org` (`NU1301: PartialChain`) |

---

## 1. Shared Backend Integration Contract

Both clients adhere to the same FastAPI backend rules:

- **Default base URL:** `http://127.0.0.1:8000` (canonical prefix `/api/v1`; `https://` required for non-loopback remote hosts).
- **Health monitoring:** Polls `/api/v1/health/ready` (`DB Ready`, `DB Degraded`, `API Offline`); Login screen tests `/api/v1/health/live` + `/api/v1/health/ready`.
- **Exact money handling:** Monetary values are transmitted strictly as 2-decimal strings (no floating-point rounding), matching backend `MoneyDecimal`.
- **Idempotency:** Payment, refund, and reversal requests send a UUID `Idempotency-Key` header and surface `X-Idempotency-Replayed: true` replays.
- **Correlation IDs & errors:** Every request attaches `X-Correlation-ID`; backend `{ error: { code, message, correlation_id } }` envelopes are displayed with safe messages.
- **Room state separation:** Operational state (`ready`, `cleaning`, `maintenance`) is displayed separately from date-based availability (`[check_in_date, check_out_date)`).
- **Permission-gated UI:** Navigation and actions respect `user.effective_permissions` from `/api/v1/auth/login` and `/api/v1/auth/me` (backend `403` remains authoritative).

---

## 2. Electron + HeroUI v3 Client (`desktop/`)

### Architecture & Security
- **Main process (`src/main/`):**
  - `store.ts`: Stores the opaque bearer token encrypted via Electron `safeStorage` (in-memory fallback if OS encryption is unavailable).
  - `apiProxy.ts`: Executes all backend HTTP calls from the main process via Node `fetch`, keeping bearer tokens out of renderer JavaScript and avoiding CORS issues in packaged builds.
  - `index.ts`: Hardened `BrowserWindow` (`contextIsolation: true`, `nodeIntegration: false`, `sandbox: true`), Windows `NetworkServiceSandbox` compatibility switch, dynamic CSP (dev-friendly for Vite HMR, strict in production), single-instance lock.
- **Preload (`src/preload/`):** Minimal typed `window.stayeasyDesktop` bridge.
- **Renderer (`src/renderer/src/`):** Light-first theme with Dark Mode toggle (`@import "tailwindcss";` followed by `@import "@heroui/styles";`).

### Screens
`LoginPage`, `DashboardPage`, `AvailabilityPage`, `BookingsPage` (with detail modal: Confirm, Check-In, Check-Out with balance override, Extend, Change Room, Cancel, Allocations, Occupants, Balance tabs), `GuestsPage`, `PaymentsPage`, `ReportsPage`, `HotelSettingsPage`, and `AdminPage` (staff & audit logs).

### Commands
```powershell
cd e:\StaySafe\desktop
pnpm install       # Note: pnpm 12 may require: node node_modules\electron\install.js
pnpm dev           # Launch Vite + Electron dev window
pnpm run typecheck # Check main/preload and renderer TypeScript
pnpm run test      # Run Vitest unit tests
pnpm run build     # Build out/main, out/preload, and out/renderer
```

---

## 3. Native C# WinUI 3 Client (`desktop-win/`)

### Solution Structure
- `StayEasy.sln`
- `src/StayEasy.Core/` (`net10.0`) — Domain enums, all 26 `Permissions`, DTO records, `DecimalStringJsonConverter` & `MoneyFormatter`, `DpapiSessionStore` (Windows DPAPI `CurrentUser` scope), `JsonSettingsStore`, `BackendUrlValidator`, `StayEasyApiClient`, `AuthState`, and 9 `CommunityToolkit.Mvvm` ViewModels.
- `src/StayEasy.Desktop/` (`net10.0-windows10.0.19041.0`, unpackaged WinUI 3) — Fluent Light-first shell with Dark Mode toggle, `NavigationView`, live health badge, DI container, and all 9 pages (`LoginPage`, `DashboardPage`, `AvailabilityPage`, `BookingsPage`, `GuestsPage`, `PaymentsPage`, `ReportsPage`, `HotelSettingsPage`, `AdminPage`).
- `tests/StayEasy.Tests/` (`net10.0`, xUnit) — Unit tests for decimal money serialization/formatting, URL validation, idempotent replay headers, and `401` session expiration cleanup.

### Commands
*(Requires .NET 10 runtime & SDK; e.g., .NET 11.0.101 SDK installed at `C:\Program Files\dotnet\dotnet.exe`.)*

```powershell
cd e:\StaySafe\desktop-win
dotnet restore StayEasy.sln
dotnet test StayEasy.sln
dotnet build StayEasy.sln -p:Platform=x64
dotnet run --project src\StayEasy.Desktop\StayEasy.Desktop.csproj -p:Platform=x64
```

### Known Environment Note
In the build shell, `dotnet restore` encountered `NU1301: The remote certificate is invalid because of errors in the certificate chain: PartialChain` contacting `api.nuget.org`. Run restore/build from a standard Windows terminal whose root CA store trusts `api.nuget.org` (never disable TLS verification).
