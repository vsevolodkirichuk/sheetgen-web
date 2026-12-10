import { useEffect, useState, type FormEvent } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useAppDispatch, useAppSelector } from '../app/hooks';
import { Button } from '../components/ui/Button';
import { TextField } from '../components/ui/Field';
import { Segmented } from '../components/ui/Segmented';
import {
  clearAuthError,
  fetchMe,
  loginUser,
  registerUser,
  selectAuth,
} from '../features/auth/authSlice';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import styles from './LoginPage.module.css';

type Mode = 'login' | 'register';

export function LoginPage() {
  const [mode, setMode] = useState<Mode>('login');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [submitted, setSubmitted] = useState(false);

  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const location = useLocation();
  const { status, submitStatus, error } = useAppSelector(selectAuth);
  const from = (location.state as { from?: string } | null)?.from || '/';

  useDocumentTitle(mode === 'login' ? 'Вход' : 'Регистрация');

  useEffect(() => {
    if (status === 'idle') void dispatch(fetchMe());
  }, [dispatch, status]);

  useEffect(() => {
    if (status === 'authenticated') {
      navigate(from, { replace: true });
    }
  }, [status, from, navigate]);

  const switchMode = (next: Mode) => {
    setMode(next);
    setSubmitted(false);
    dispatch(clearAuthError());
  };

  const clientErrors: Record<string, string> = {};
  if (mode === 'register' && name.trim().length < 2) {
    clientErrors.name = 'Имя должно быть не короче 2 символов.';
  }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
    clientErrors.email = 'Введите корректный адрес электронной почты.';
  }
  if (mode === 'register' ? password.length < 6 : password.length === 0) {
    clientErrors.password =
      mode === 'register' ? 'Пароль должен содержать минимум 6 символов.' : 'Введите пароль.';
  }

  const serverFields = error?.fieldErrors ?? {};
  const errorFor = (key: string) =>
    submitted ? (clientErrors[key] ?? serverFields[key]) : serverFields[key];

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (Object.keys(clientErrors).length > 0) return;
    if (mode === 'register') {
      await dispatch(registerUser({ name: name.trim(), email: email.trim(), password }));
    } else {
      await dispatch(loginUser({ email: email.trim(), password }));
    }
  };

  const fillDemo = () => {
    switchMode('login');
    setEmail('demo@sheetgen.local');
    setPassword('demo1234');
  };

  return (
    <section className={styles.wrap} aria-labelledby="page-title">
      <div className={styles.head}>
        <h1 id="page-title" className="page-title">
          {mode === 'login' ? 'Вход в аккаунт' : 'Регистрация'}
        </h1>
        <p className="muted">
          У каждого пользователя свои загруженные модели, чертежи и история построений.
        </p>
      </div>

      <form className={styles.card} onSubmit={handleSubmit} noValidate>
        <Segmented<Mode>
          legend="Режим"
          hideLegend
          name="auth-mode"
          value={mode}
          onChange={switchMode}
          options={[
            { value: 'login', label: 'Вход' },
            { value: 'register', label: 'Регистрация' },
          ]}
        />

        {error && !error.fieldErrors && (
          <div className={styles.alert} role="alert">
            {error.message}
          </div>
        )}

        {mode === 'register' && (
          <TextField
            label="Имя"
            required
            autoComplete="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            error={errorFor('name')}
          />
        )}

        <TextField
          label="Email"
          type="email"
          required
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={errorFor('email')}
          placeholder="name@example.com"
        />

        <TextField
          label="Пароль"
          type="password"
          required
          autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={errorFor('password')}
          hint={mode === 'register' ? 'Не короче 6 символов' : undefined}
        />

        <Button type="submit" block loading={submitStatus === 'loading'}>
          {mode === 'login' ? 'Войти' : 'Создать аккаунт'}
        </Button>
      </form>

      <aside className={styles.demo} aria-label="Демонстрационный аккаунт">
        <p>
          <strong>Демо-аккаунт с готовыми примерами:</strong> <code>demo@sheetgen.local</code> /{' '}
          <code>demo1234</code>
        </p>
        <Button variant="ghost" size="sm" onClick={fillDemo}>
          Подставить логин и пароль
        </Button>
      </aside>
    </section>
  );
}
