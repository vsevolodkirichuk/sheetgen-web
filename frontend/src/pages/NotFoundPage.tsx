import { ButtonLink } from '../components/ui/Button';
import { EmptyState } from '../components/ui/States';
import { useDocumentTitle } from '../hooks/useDocumentTitle';

export function NotFoundPage() {
  useDocumentTitle('Страница не найдена');
  return (
    <EmptyState
      title="Такой страницы нет"
      action={<ButtonLink to="/">К списку чертежей</ButtonLink>}
    >
      Возможно, ссылка устарела или в адресе опечатка.
    </EmptyState>
  );
}
