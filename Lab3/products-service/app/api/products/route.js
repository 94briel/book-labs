// app/api/products/route.js
import { NextResponse } from 'next/server'
import { getAllProducts, createProduct } from '@/lib/products'

export async function GET() {
  return NextResponse.json(getAllProducts())
}

export async function POST(request) {
  let data
  try {
    data = await request.json()
  } catch (error) {
    return NextResponse.json(
      { error: 'Request body is not valid JSON' },
      { status: 400 }
    )
  }

  if (!data.name || data.price === undefined) {
    return NextResponse.json(
      { error: 'name and price are required' },
      { status: 400 }
    )
  }

  const product = createProduct(data)

  return NextResponse.json(product, {
    status: 201,
    headers: { Location: `/api/products/${product.id}` }
  })
}