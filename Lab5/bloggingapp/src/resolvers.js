// src/resolvers.js
import db from './db.js'
import { PubSub } from 'graphql-subscriptions'

const pubsub = new PubSub()

const nextId = (rows) => String(rows.reduce((max, row) => Math.max(max, Number(row.id)), 0) + 1)

export const resolvers = {
  Query: {
    people: () => db.people,
    posts: () => db.posts,
    post: (_, { id }) => db.posts.find((post) => post.id === id)
  },
  Post: {
    author: (parent) => {
      console.log(`Resolving author for post ${parent.id}`)
      return db.people.find((person) => person.id === parent.author_id)
    }
  },
  Person: {
    posts: (parent) => db.posts.filter((post) => post.author_id === parent.id)

  },
  Mutation: {
    addPerson: (_, args) => {
      const person = { ...args.person, id: nextId(db.people) }
      db.people.push(person)
      pubsub.publish('PERSON_ADDED', { personAdded: person })
      return person
    },
    updatePerson: (_, args) => {
      const person = db.people.find((p) => p.id === args.id)
      if (!person) {
        throw new Error(`No person with id ${args.id} is available`)
      }
      for (const [field, value] of Object.entries(args.changes)) {
        if (value !== null) person[field] = value
      }
      return person
    },
    deletePerson: (_, args) => {
      const before = db.people.length
      db.people = db.people.filter((person) => person.id !== args.id)
      db.posts = db.posts.filter((post) => post.author_id !== args.id)
      return db.people.length < before
    }
  },
  Subscription: {
    personAdded: {
      subscribe: () => pubsub.asyncIterableIterator(['PERSON_ADDED'])
    }
  }
}