import { createContext, useContext, useEffect, useRef, type ComponentRef } from 'react';
import { AccessibilityInfo, Platform, Pressable, StyleSheet, Text, TextInput, View, type TextInputProps, type TextProps } from 'react-native';
import type { Preferences } from './preferences';

export function palette(p: Preferences) {
  const dark = p.dark;
  return {
    background: dark ? (p.contrast ? '#000000' : '#101722') : (p.contrast ? '#FFFFFF' : '#F3F5F8'),
    surface: dark ? (p.contrast ? '#000000' : '#1B2636') : '#FFFFFF',
    ink: dark ? '#FFFFFF' : (p.contrast ? '#000000' : '#101828'),
    muted: dark ? '#D1DAE7' : (p.contrast ? '#000000' : '#374151'),
    border: dark ? '#AAB8CA' : (p.contrast ? '#000000' : '#667286'),
    primary: p.contrast && dark ? '#CBE5FF' : '#0B2D59',
    onPrimary: p.contrast && dark ? '#07101C' : '#FFFFFF',
    scale: p.size === 'extraLarge' ? 1.35 : p.size === 'large' ? 1.2 : 1,
  };
}
export const Theme = createContext<ReturnType<typeof palette>>(null!);
export const useTheme = () => useContext(Theme);

export function Copy({ size = 16, bold, style, ...props }: TextProps & { size?: number; bold?: boolean }) {
  const t = useTheme();
  return <Text {...props} style={[{ color: t.ink, fontSize: size * t.scale, fontWeight: bold ? '700' : '400' }, style]} />;
}

export function ScreenTitle({ children, active = true }: { children: string; active?: boolean }) {
  const t = useTheme();
  const ref = useRef<ComponentRef<typeof Text>>(null);
  useEffect(() => {
    if (!active || Platform.OS !== 'android') return;
    const frame = requestAnimationFrame(() => {
      if (ref.current) AccessibilityInfo.sendAccessibilityEvent(ref.current, 'focus');
    });
    return () => cancelAnimationFrame(frame);
  }, [active]);
  return <Text ref={ref} accessibilityRole="header" style={{ color: t.ink, fontSize: 28 * t.scale, fontWeight: '700' }}>
    {children}
  </Text>;
}

export function Button({ label, onPress, disabled, selected, quiet, role }: {
  label: string; onPress: () => void; disabled?: boolean; selected?: boolean; quiet?: boolean; role?: 'link';
}) {
  const t = useTheme();
  const filled = !quiet || selected;
  return <Pressable accessibilityRole={role ?? (selected === undefined ? 'button' : 'tab')}
    accessibilityState={{ disabled, selected }} onPress={onPress} disabled={disabled}
    style={({ pressed }) => [styles.button, {
      backgroundColor: filled ? t.primary : t.surface, borderColor: t.border, borderWidth: quiet ? 1 : 0,
      opacity: pressed || disabled ? 0.8 : 1,
    }]}>
    <Copy bold style={{ color: filled ? t.onPrimary : t.ink, textAlign: 'center' }}>{label}</Copy>
  </Pressable>;
}

export function Field({ label, ...props }: TextInputProps & { label: string }) {
  const t = useTheme();
  return <View style={{ gap: 6 }}>
    <Copy bold importantForAccessibility="no">{label}</Copy>
    <TextInput {...props} placeholderTextColor={t.muted} style={[styles.field, {
      color: t.ink, borderColor: t.border, backgroundColor: t.surface, fontSize: 17 * t.scale,
    }]} />
  </View>;
}

export function Card({ children }: { children: React.ReactNode }) {
  const t = useTheme();
  return <View style={[styles.card, { backgroundColor: t.surface, borderColor: t.border }]}>{children}</View>;
}

export const styles = StyleSheet.create({
  page: { flexGrow: 1, padding: 20, gap: 16, width: '100%', maxWidth: 640, alignSelf: 'center' },
  button: { minHeight: 48, borderRadius: 12, justifyContent: 'center', paddingHorizontal: 12, paddingVertical: 8 },
  card: { borderWidth: 1, borderRadius: 16, padding: 16, gap: 10 },
  field: { minHeight: 48, borderWidth: 1, borderRadius: 10, paddingHorizontal: 12, paddingVertical: 8 },
});
