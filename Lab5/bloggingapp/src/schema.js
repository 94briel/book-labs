// src/schema.js
export const typeDefs = `#graphql
  type Person {
    id: ID!
    name: String!
    age: Int!
    posts: [Post!]!
  }

  type Post {
    id: ID!
    title: String!
    author: Person!
  }

  type Query {
    people: [Person!]!
    posts: [Post!]!
    post(id: ID!): Post
  }

  type Mutation {
    addPerson(person: AddPersonInput!): Person!
    updatePerson(id: ID!, changes: UpdatePersonInput!): Person!
    deletePerson(id: ID!): Boolean!
  }

  type Subscription {
    personAdded: Person!
  }

  input AddPersonInput {
    name: String!
    age: Int!
  }

  input UpdatePersonInput {
    name: String
    age: Int
  }
`
