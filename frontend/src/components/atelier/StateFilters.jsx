/**
 * The state chips on a line of their own, for the page whose toolbar has no room for them; the aside on
 * the right is a link that clears the search and filters.
 */
import { FilterChips } from './FilterChips'

export function StateFilters({ aside, ...chips }) {
  return (
    <div className="filters-row">
      <FilterChips {...chips} />
      <div className="active-filters">{aside}</div>
    </div>
  )
}

export default StateFilters
