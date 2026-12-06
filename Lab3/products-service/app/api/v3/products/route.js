// app/api/v3/products/route.js
import { NextResponse } from 'next/server'
import { getAllProducts } from '@/lib/products'
import { ProductCollection } from '@/lib/transformers'
import { paginate } from '@/lib/pagination'

export async function GET(request) {
  const searchParams = request.nextUrl.searchParams
  const page = parseInt(searchParams.get('page')) || 1
  const perPage = parseInt(searchParams.get('perPage')) || 2

  const result = paginate(getAllProducts(), page, perPage)
  const collection = new ProductCollection(result.data, result.pagination)

  return NextResponse.json(collection.toResponse())
}
