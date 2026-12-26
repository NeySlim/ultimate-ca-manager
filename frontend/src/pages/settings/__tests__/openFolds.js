import { fireEvent } from '@testing-library/react'

/** Opens every folded part of a section, those that open inside another included. */
export function openFolds(root = document) {
  for (let closed; (closed = root.querySelector('.fold-toggle[aria-expanded="false"]'));) fireEvent.click(closed)
}
