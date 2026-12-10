import { useEffect } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAppDispatch, useAppSelector } from '../app/hooks';
import { fetchMe, selectAuth } from '../features/auth/authSlice';
import { Skeleton } from './ui/States';

/** Защищённый маршрут: проверяет сессию через GET /api/auth/me и перенаправляет на /login. */
export function RequireAuth() {
  const dispatch = useAppDispatch();
  const { status } = useAppSelector(selectAuth);
  const location = useLocation();

  useEffect(() => {
    if (status === 'idle') {
      void dispatch(fetchMe());
    }
  }, [dispatch, status]);

  if (status === 'idle' || status === 'loading') {
    return (
      <div
        style={{ display: 'flex', flexDirection: 'column', gap: 14 }}
        aria-busy="true"
        aria-label="Проверка сессии"
      >
        <Skeleton height={38} width="32%" />
        <Skeleton height={180} />
      </div>
    );
  }

  if (status === 'anonymous') {
    const from = `${location.pathname}${location.search}`;
    return <Navigate to="/login" replace state={{ from }} />;
  }

  return <Outlet />;
}
