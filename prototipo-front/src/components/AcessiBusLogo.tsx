interface AcessiBusLogoProps {
  className?: string;
  alt?: string;
}

export function AcessiBusLogo({ className = 'auth-logo-horizontal', alt = 'AcessiBus' }: AcessiBusLogoProps) {
  return (
    <img className={className} src="/logo-horizontal.svg" alt={alt} width="410" height="104" />
  );
}
