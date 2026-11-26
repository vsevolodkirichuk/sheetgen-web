import { useAppDispatch, useAppSelector } from '../app/hooks';
import {
  resetFilters,
  setQuery,
  setSort,
  setStandard,
  setStatus,
  type FiltersState,
  type SortOrder,
  type StatusFilter,
} from '../features/drawings/filtersSlice';
import { selectFilters, selectFiltersActive } from '../features/drawings/selectors';
import { Button } from './ui/Button';
import { SelectField, TextField } from './ui/Field';
import { Segmented } from './ui/Segmented';
import styles from './DrawingsToolbar.module.css';

const STATUS_OPTIONS: { value: StatusFilter; label: string }[] = [
  { value: 'all', label: 'Все' },
  { value: 'ready', label: 'Готовые' },
  { value: 'in_progress', label: 'Строятся' },
  { value: 'error', label: 'С ошибкой' },
];

const SORT_OPTIONS: { value: SortOrder; label: string }[] = [
  { value: 'newest', label: 'Сначала новые' },
  { value: 'oldest', label: 'Сначала старые' },
  { value: 'name', label: 'По наименованию' },
];

export function DrawingsToolbar() {
  const dispatch = useAppDispatch();
  const filters = useAppSelector(selectFilters);
  const active = useAppSelector(selectFiltersActive);

  return (
    <div className={styles.toolbar} role="search" aria-label="Поиск и фильтры чертежей">
      <div className={styles.search}>
        <TextField
          label="Поиск"
          type="search"
          placeholder="Наименование, обозначение или файл"
          value={filters.query}
          onChange={(e) => dispatch(setQuery(e.target.value))}
        />
      </div>
      <div className={styles.standard}>
        <Segmented<FiltersState['standard']>
          legend="Стандарт"
          name="filter-standard"
          value={filters.standard}
          onChange={(v) => dispatch(setStandard(v))}
          options={[
            { value: 'all', label: 'Все' },
            { value: 'GOST', label: 'ГОСТ' },
            { value: 'ISO', label: 'ISO' },
            { value: 'ASME', label: 'ASME' },
          ]}
        />
      </div>
      <SelectField
        label="Статус"
        value={filters.status}
        options={STATUS_OPTIONS}
        onChange={(e) => dispatch(setStatus(e.target.value as StatusFilter))}
      />
      <SelectField
        label="Порядок"
        value={filters.sort}
        options={SORT_OPTIONS}
        onChange={(e) => dispatch(setSort(e.target.value as SortOrder))}
      />
      {active && (
        <div className={styles.reset}>
          <Button variant="ghost" size="sm" onClick={() => dispatch(resetFilters())}>
            Сбросить фильтры
          </Button>
        </div>
      )}
    </div>
  );
}
