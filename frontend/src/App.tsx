import { Route, Routes } from 'react-router-dom';
import { AppLayout } from './components/AppLayout';
import { AboutPage } from './pages/AboutPage';
import { DrawingPage } from './pages/DrawingPage';
import { DrawingsPage } from './pages/DrawingsPage';
import { EditDrawingPage } from './pages/EditDrawingPage';
import { NewDrawingPage } from './pages/NewDrawingPage';
import { NotFoundPage } from './pages/NotFoundPage';

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<DrawingsPage />} />
        <Route path="new" element={<NewDrawingPage />} />
        <Route path="drawings/:id" element={<DrawingPage />} />
        <Route path="drawings/:id/edit" element={<EditDrawingPage />} />
        <Route path="about" element={<AboutPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
