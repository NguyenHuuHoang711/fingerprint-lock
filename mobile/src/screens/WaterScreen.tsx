import React from 'react';
import { ScrollView, Text } from 'react-native';
import { s } from '../components/ui';
import WaterCard from '../components/WaterCard';

export default function WaterScreen() {
  return (
    <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 110 }}>
      <Text style={[s.h1, { marginBottom: 14 }]}>Nguồn nước</Text>
      <WaterCard full />
    </ScrollView>
  );
}
