import { Route, Routes } from 'react-router-dom';
import { AppLayout } from './components/AppLayout';
import { RequireAuth } from './components/RequireAuth';
import { AboutPage } from './pages/AboutPage';
import { DrawingPage } from './pages/DrawingPage';
import { DrawingsPage } from './pages/DrawingsPage';
import { EditDrawingPage } from './pages/EditDrawingPage';
import { LoginPage } from './pages/LoginPage';
import { NewDrawingPage } from './pages/NewDrawingPage';
import { NotFoundPage } from './pages/NotFoundPage';

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route path="login" element={<LoginPage />} />
        <Route path="about" element={<AboutPage />} />
        <Route element={<RequireAuth />}>
          <Route index element={<DrawingsPage />} />
          <Route path="new" element={<NewDrawingPage />} />
          <Route path="drawings/:id" element={<DrawingPage />} />
          <Route path="drawings/:id/edit" element={<EditDrawingPage />} />
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
