/* Inline stroke icons (24px grid). Decorative: hidden from screen readers. */
import type { ReactNode } from 'react'

function Icon({ children, size = 18 }: { children: ReactNode; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  )
}

export const ChipIcon = () => (
  <Icon>
    <rect x="6" y="6" width="12" height="12" rx="2" />
    <path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4" />
  </Icon>
)

export const SuppliersIcon = () => (
  <Icon>
    <path d="M3 21V9l6-4v4l6-4v4l6-4v16z" />
    <path d="M8 17h2M14 17h2" />
  </Icon>
)

export const OrdersIcon = () => (
  <Icon>
    <path d="M6 3h9l4 4v14H6z" />
    <path d="M14 3v5h5M9 13h7M9 17h5" />
  </Icon>
)

export const TruckIcon = () => (
  <Icon>
    <path d="M2 6h11v10H2zM13 10h4l3 3v3h-7" />
    <circle cx="6" cy="18" r="2" />
    <circle cx="17" cy="18" r="2" />
  </Icon>
)

export const WarehouseIcon = () => (
  <Icon>
    <path d="M3 21V8l9-5 9 5v13" />
    <path d="M7 21v-8h10v8M7 17h10" />
  </Icon>
)

export const MapIcon = () => (
  <Icon>
    <path d="M9 4L3 6v14l6-2 6 2 6-2V4l-6 2z" />
    <path d="M9 4v14M15 6v14" />
  </Icon>
)

export const UploadIcon = () => (
  <Icon size={16}>
    <path d="M12 16V4M7 9l5-5 5 5M4 20h16" />
  </Icon>
)

export const SparkIcon = () => (
  <Icon size={16}>
    <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z" />
  </Icon>
)

export const CheckIcon = () => (
  <Icon size={16}>
    <path d="M5 12l5 5 9-10" />
  </Icon>
)

export const AlertIcon = () => (
  <Icon size={16}>
    <path d="M12 3l10 18H2z" />
    <path d="M12 10v5M12 18h.01" />
  </Icon>
)

export const InboxIcon = () => (
  <Icon size={28}>
    <path d="M3 13l3-8h12l3 8v6H3z" />
    <path d="M3 13h5l1 3h6l1-3h5" />
  </Icon>
)

export const LogoMark = () => (
  <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true" focusable="false">
    <rect width="28" height="28" rx="7" fill="#14b8a6" />
    <path d="M7 18l4.5-4.5 3 3L21 10" fill="none" stroke="#04201d" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    <circle cx="21" cy="10" r="1.8" fill="#04201d" />
  </svg>
)
