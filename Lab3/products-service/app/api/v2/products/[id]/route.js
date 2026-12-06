// app/api/v2/products/[id]/route.js
import { NextResponse } from 'next/server'
import { getProductById } from '@/lib/products'
import { ProductResource } from '@/lib/transformers'

export async function GET(request, { params }) {
  const { id } = await params
  const product = getProductById(id)

  if (!product) {
    return NextResponse.json(
      { error: `No product with id ${id} is available` },
      { status: 404 }
    )
  }

  return NextResponse.json(new ProductResource(product).transform())
}
