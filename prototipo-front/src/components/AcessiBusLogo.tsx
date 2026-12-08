interface AcessiBusLogoProps {
  className?: string;
}

export function AcessiBusLogo({ className = 'auth-logo-horizontal' }: AcessiBusLogoProps) {
  return (
    <img className={className} src="/logo-horizontal.svg" alt="AcessiBus" width="410" height="104" />
  );
}
