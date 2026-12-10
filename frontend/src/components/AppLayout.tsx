import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import { useAppDispatch, useAppSelector } from '../app/hooks';
import { logoutUser, selectUser } from '../features/auth/authSlice';
import { resetFilters } from '../features/drawings/filtersSlice';
import { Button, ButtonLink } from './ui/Button';
import styles from './AppLayout.module.css';

const LANDING_URL = 'https://vsevolodkirichuk.github.io/sheetgen-web/';
const REPO_URL = 'https://github.com/vsevolodkirichuk/sheetgen-web';

export function AppLayout() {
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const user = useAppSelector(selectUser);

  const navClass = ({ isActive }: { isActive: boolean }) =>
    isActive ? `${styles.navLink} ${styles.active}` : styles.navLink;

  const handleLogout = async () => {
    await dispatch(logoutUser());
    dispatch(resetFilters());
    navigate('/login', { replace: true });
  };

  return (
    <div className={styles.shell}>
      <a className={styles.skip} href="#main">
        Перейти к содержанию
      </a>
      <header className={styles.header}>
        <div className={styles.headerInner}>
          <NavLink to="/" className={styles.brand} aria-label="Sheetgen Web, мои чертежи">
            <svg className={styles.mark} viewBox="0 0 30 14" aria-hidden="true">
              <polygon points="1,5 11,3 11,11 1,9" />
              <circle cx="22" cy="7" r="5.5" />
              <circle cx="22" cy="7" r="2.6" />
            </svg>
            <span className={styles.brandName}>Sheetgen Web</span>
          </NavLink>
          <nav aria-label="Основное меню" className={styles.nav}>
            {user && (
              <NavLink to="/" end className={navClass}>
                Мои чертежи
              </NavLink>
            )}
            <NavLink to="/about" className={navClass}>
              О проекте
            </NavLink>
          </nav>
          <div className={styles.cta}>
            {user ? (
              <>
                <ButtonLink to="/new" size="sm">
                  Новый чертёж
                </ButtonLink>
                <span className={styles.userName}>{user.name}</span>
                <Button variant="ghost" size="sm" onClick={handleLogout}>
                  Выйти
                </Button>
              </>
            ) : (
              <ButtonLink to="/login" size="sm" variant="secondary">
                Войти
              </ButtonLink>
            )}
          </div>
        </div>
      </header>

      <main id="main" className={styles.main} tabIndex={-1}>
        <Outlet />
      </main>

      <footer className={styles.footer}>
        <span>Sheetgen Web — full-stack приложение (Fastify, SQLite, sheetgen, WebSocket).</span>
        <span className={styles.footerLinks}>
          <a href={LANDING_URL}>О сервисе</a>
          <a href={REPO_URL}>Исходный код</a>
        </span>
      </footer>
    </div>
  );
}
