// lib/pagination.js
export function paginate(items, page = 1, perPage = 2) {
  const offset = (page - 1) * perPage
  const totalPages = Math.ceil(items.length / perPage)

  return {
    data: items.slice(offset, offset + perPage),
    pagination: {
      currentPage: page,
      perPage: perPage,
      total: items.length,
      totalPages: totalPages,
      hasNextPage: page < totalPages,
      hasPreviousPage: page > 1
    }
  }
}
