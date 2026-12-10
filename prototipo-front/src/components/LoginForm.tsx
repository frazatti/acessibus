import { useState, type FormEventHandler, type Ref } from 'react';

interface LoginFields {
  username: string;
  password: string;
}

interface LoginFormProps {
  headingRef: Ref<HTMLHeadingElement>;
  fields: LoginFields;
  onFieldsChange: (fields: LoginFields) => void;
  onSubmit: FormEventHandler<HTMLFormElement>;
  loginError: string;
  isLoggingIn: boolean;
}

export function LoginForm({ headingRef, fields, onFieldsChange, onSubmit, loginError, isLoggingIn }: LoginFormProps) {
  const [showPassword, setShowPassword] = useState(false);

  return (
    <div className="auth-form-wrap">
      <div className="auth-form-header">
        <h1 id="login-form-title" ref={headingRef} tabIndex={-1}>Entrar no AcessiBus</h1>
      </div>

      <form className="login-form" onSubmit={onSubmit}>
        <div className="input-group">
          <label id="login-username-label" htmlFor="login-username" aria-hidden="true">Usuário</label>
          <input
            id="login-username"
            name="username"
            aria-labelledby="login-username-label"
            autoCapitalize="none"
            spellCheck={false}
            type="text"
            autoComplete="username"
            value={fields.username}
            onChange={e => onFieldsChange({ ...fields, username: e.target.value })}
            required
          />
        </div>

        <div className="input-group">
          <label id="login-password-label" htmlFor="login-password" aria-hidden="true">Digite sua senha</label>
          <div className="password-wrapper">
            <input
              id="login-password"
              name="password"
              aria-labelledby="login-password-label"
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              value={fields.password}
              onChange={e => onFieldsChange({ ...fields, password: e.target.value })}
              required
            />
            <button
              type="button"
              className="toggle-pass-btn"
              onClick={() => setShowPassword(visible => !visible)}
              aria-label="Mostrar senha"
              aria-pressed={showPassword}
            >
              {showPassword ? (
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
                  <line x1="1" y1="1" x2="23" y2="23" />
                </svg>
              ) : (
                <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                  <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                  <circle cx="12" cy="12" r="3" />
                </svg>
              )}
            </button>
          </div>
        </div>

        <button className="login-btn" type="submit" disabled={isLoggingIn}>
          <svg className="login-btn-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            <path d="M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4" />
            <polyline points="10 17 15 12 10 7" />
            <line x1="15" y1="12" x2="3" y2="12" />
          </svg>
          <span>{isLoggingIn ? "Autenticando..." : "Entrar"}</span>
        </button>
        <div role="alert" className={loginError ? "error-message" : "sr-only"}>
          {loginError}
        </div>
      </form>
      <div className="sr-only" role="status">
        {isLoggingIn ? "Autenticando. Aguarde." : ""}
      </div>
    </div>
  );
}
