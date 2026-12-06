// app/api/v2/products/route.js
import { NextResponse } from 'next/server'
import { getAllProducts } from '@/lib/products'
import { ProductResource } from '@/lib/transformers'

export async function GET() {
  return NextResponse.json(ProductResource.collection(getAllProducts()))
}
